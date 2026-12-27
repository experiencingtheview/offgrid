"""Safe local drone fleet planning, preflight, and simulator.

This is the drone side of the OffGrid control center.  It is deliberately
offline-first and conservative:

* drones are saved in a private local file and never need a cloud account;
* optional endpoints must be private-LAN HTTP(S) addresses without credentials;
* missions are bounded by a geofence, altitude, speed, distance, and payload
  rules; weapon, explosive, poison, and harmful payloads are refused;
* planning and preflight make no radio or network contact;
* execution is a local simulation/dry-run unless the caller explicitly passes a
  hardware adapter and confirms the mission;
* all state stays under ``<root>/.offgrid/command-center`` with owner-only
  permissions and no secret values.
"""

from __future__ import annotations

import copy
import json
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .lan_http import is_lan_url, pinned_http_opener, resolve_lan_url
from .path_safety import is_link_like
from .private import append_private_text, ensure_private_dir, harden_file, write_private_text

STATE_DIRECTORY = Path(".offgrid") / "command-center"
STATE_FILENAME = "drones.json"
LOG_FILENAME = "drone-log.jsonl"
SCHEMA_VERSION = 1
MAX_DRONES = 64
MAX_MISSIONS = 200
MAX_LOG_LINES = 400
MAX_LOG_READ = 50
MAX_WAYPOINTS = 50
MAX_MISSION_DISTANCE_M = 5000.0
MIN_ALTITUDE_M = 1.0
MAX_ALTITUDE_M = 120.0
MIN_SPEED_MPS = 0.5
MAX_SPEED_MPS = 25.0
MIN_GEOFENCE_RADIUS_M = 20.0
MAX_GEOFENCE_RADIUS_M = 5000.0
DEFAULT_GEOFENCE_RADIUS_M = 1000.0
MIN_GPS_SATELLITES = 6
MIN_BATTERY_RESERVE_PERCENT = 20.0
MAX_PLANNED_BATTERY_PERCENT = 80.0
BATTERY_BASE_PERCENT = 5.0
BATTERY_PER_KM_PERCENT = 12.0
BATTERY_PER_MINUTE_PERCENT = 1.5
HOVER_SECONDS = 15.0
EARTH_RADIUS_M = 6371008.8
MAX_RESPONSE_BYTES = 64 * 1024

DRONE_KINDS = ("simulator", "quadcopter", "fixed_wing", "rover", "camera")
DRONE_CAPABILITIES = ("speaker", "microphone")
SAFE_PAYLOADS = ("", "none", "camera", "sensor", "mapping", "supplies", "sample")
MAX_AUTOPILOT_REPORT_CHARS = 60_000
MAX_KEEP_OUT_ZONES = 8
MAX_KEEP_OUT_NAME_CHARS = 60
MIN_KEEP_OUT_RADIUS_M = 5.0
MAX_KEEP_OUT_RADIUS_M = 500.0
DEFAULT_KEEP_OUT_NAME = "Keep-out zone"
MAX_WIND_MPS = 25.0
MIN_TEMP_C = -30.0
MAX_TEMP_C = 50.0
DEFAULT_WIND_MPS = 0.0
DEFAULT_TEMP_C = 15.0
BASE_TEMP_C = 10.0
WIND_BATTERY_PERCENT_PER_MPS = 4.0
COLD_BATTERY_PERCENT_PER_DEGREE = 1.0
_HAZARD_WORDS = re.compile(
    r"(?i)\b(weapon|weapons|weaponize|bomb|bombs|explosive|explosives|grenade|"
    r"missile|ammunition|firearm|attack|strike|assassinate|poison|poisonous|"
    r"toxic|harmful\s+spray|chemical\s+spray|arson|sabotage)\b"
)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_SECRET_TEXT = re.compile(
    r"(?i)(bearer\s+\S+|(?:token|password|passwd|secret|api[_-]?key)\s*[:=]\s*\S+)"
)


class DroneError(ValueError):
    """A drone record, plan, or operation was refused with a clear reason."""


def _clean_text(
    value: Any,
    label: str,
    *,
    limit: int,
    allow_empty: bool = False,
    redact: bool = False,
) -> str:
    if value is None:
        text = ""
    elif isinstance(value, str):
        text = value
    else:
        raise DroneError(f"{label} must be text")
    if _CONTROL.search(text):
        raise DroneError(f"{label} must not contain control characters")
    text = re.sub(r"\s+", " ", text).strip()
    if not text and not allow_empty:
        raise DroneError(f"{label} is required")
    if len(text) > limit:
        raise DroneError(f"{label} is too long (maximum {limit} characters)")
    if redact:
        text = _SECRET_TEXT.sub("[redacted]", text)
    return text


def _number(
    value: Any,
    label: str,
    *,
    minimum: float = -math.inf,
    maximum: float = math.inf,
) -> float:
    if isinstance(value, bool) or value is None:
        raise DroneError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise DroneError(f"{label} must be a number") from exc
    if not math.isfinite(number):
        raise DroneError(f"{label} must be a finite number")
    if number < minimum or number > maximum:
        raise DroneError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def _integer(value: Any, label: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or value is None:
        raise DroneError(f"{label} must be a whole number")
    if isinstance(value, float) and not value.is_integer():
        raise DroneError(f"{label} must be a whole number")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise DroneError(f"{label} must be a whole number") from exc
    if number < minimum or number > maximum:
        raise DroneError(f"{label} must be between {minimum} and {maximum}")
    return number


def _bool(value: Any, label: str) -> bool:
    if isinstance(value, bool):
        return value
    raise DroneError(f"{label} must be true or false")


def _default_capabilities() -> Dict[str, bool]:
    return {name: False for name in DRONE_CAPABILITIES}


def _normalize_capabilities(value: Any) -> Dict[str, bool]:
    if value is None:
        return _default_capabilities()
    if not isinstance(value, Mapping):
        raise DroneError("capabilities must be an object with true or false values")
    unknown = set(value) - set(DRONE_CAPABILITIES)
    if unknown:
        raise DroneError(
            "capabilities has unknown fields: " + ", ".join(sorted(unknown))
        )
    result = _default_capabilities()
    for name in DRONE_CAPABILITIES:
        if name in value:
            result[name] = _bool(value[name], f"capability {name}")
    return result


def drone_capabilities(drone: Any) -> Dict[str, bool]:
    """Return the speaker and microphone flags for a saved drone record."""
    raw = drone.get("capabilities") if isinstance(drone, Mapping) else None
    try:
        return _normalize_capabilities(raw)
    except DroneError:
        return _default_capabilities()


def contains_harmful_text(value: Any) -> bool:
    """Return True when text contains weapon, attack, poison or harmful words."""
    return bool(_HAZARD_WORDS.search(str(value or "")))


def _normalize_stored_telemetry(value: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(value, Mapping):
        return None
    try:
        clean: Dict[str, Any] = {
            "battery_percent": round(
                _number(value.get("battery_percent"), "battery_percent", minimum=0.0, maximum=100.0),
                1,
            ),
            "gps_satellites": _integer(
                value.get("gps_satellites"), "gps_satellites", minimum=0, maximum=40
            ),
            "link_ok": _bool(value.get("link_ok"), "link_ok"),
            "home_set": _bool(value.get("home_set"), "home_set"),
            "altitude_m": round(
                _number(value.get("altitude_m"), "altitude_m", minimum=0.0, maximum=1000.0),
                1,
            ),
            "distance_m": round(
                _number(value.get("distance_m"), "distance_m", minimum=0.0, maximum=100000.0),
                1,
            ),
        }
    except DroneError:
        return None
    try:
        updated = value.get("updated_at")
        if isinstance(updated, bool) or updated is None:
            raise ValueError
        timestamp = float(updated)
        if not math.isfinite(timestamp):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        timestamp = 0.0
    mode = value.get("mode")
    source = value.get("source")
    clean["mode"] = mode if isinstance(mode, str) and mode in ("simulator", "live", "read-only") else "saved"
    clean["source"] = source if isinstance(source, str) and source in ("simulator", "live", "read-only") else "saved"
    clean["updated_at"] = timestamp
    return clean


def _normalize_lan_url(value: Any, label: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise DroneError(f"{label} must be text")
    text = value.strip()
    if not text:
        return ""
    if len(text) > 500:
        raise DroneError(f"{label} is too long")
    if _CONTROL.search(text) or any(ch.isspace() for ch in text):
        raise DroneError(f"{label} must not contain spaces or control characters")
    try:
        parsed = urllib.parse.urlparse(text)
    except ValueError as exc:
        raise DroneError(f"{label} is not a valid URL") from exc
    if parsed.scheme not in ("http", "https"):
        raise DroneError(f"{label} must use http:// or https:// on the private LAN")
    if parsed.username or parsed.password:
        raise DroneError(f"{label} must not contain a username or password")
    if parsed.query or parsed.fragment:
        raise DroneError(f"{label} must not contain a query or fragment")
    if not is_lan_url(text):
        raise DroneError(
            f"{label} must be a private LAN or loopback address; public internet "
            "addresses are refused"
        )
    return text.rstrip("/")


def _normalize_geofence(value: Any, *, allow_none: bool = True) -> Optional[Dict[str, Any]]:
    if value is None:
        if allow_none:
            return None
        raise DroneError("a geofence is required")
    if not isinstance(value, dict):
        raise DroneError("geofence must be an object with center and radius_m")
    unknown = set(value) - {"center", "radius_m"}
    if unknown:
        raise DroneError("geofence has unknown fields: " + ", ".join(sorted(unknown)))
    center = value.get("center")
    if not isinstance(center, dict):
        raise DroneError("geofence center must contain lat and lon")
    extra = set(center) - {"lat", "lon"}
    if extra:
        raise DroneError("geofence center has unknown fields: " + ", ".join(sorted(extra)))
    lat = _number(center.get("lat"), "geofence latitude", minimum=-90.0, maximum=90.0)
    lon = _number(center.get("lon"), "geofence longitude", minimum=-180.0, maximum=180.0)
    radius = _number(
        value.get("radius_m", DEFAULT_GEOFENCE_RADIUS_M),
        "geofence radius_m",
        minimum=MIN_GEOFENCE_RADIUS_M,
        maximum=MAX_GEOFENCE_RADIUS_M,
    )
    return {"center": {"lat": lat, "lon": lon}, "radius_m": round(radius, 1)}


def _clean_keep_out_name(value: Any, index: int) -> str:
    if value is None:
        return DEFAULT_KEEP_OUT_NAME
    if not isinstance(value, str):
        raise DroneError(f"keep-out zone {index} name must be text")
    text = _CONTROL.sub(" ", value)
    text = re.sub(r"\s+", " ", text).strip()
    text = _SECRET_TEXT.sub("[redacted]", text)
    text = text[:MAX_KEEP_OUT_NAME_CHARS].strip()
    if contains_harmful_text(text):
        raise DroneError(f"keep-out zone {index} name contains harmful words")
    return text or DEFAULT_KEEP_OUT_NAME


def normalize_keep_out(value: Any) -> List[Dict[str, Any]]:
    """Validate named keep-out circles for a drone record."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise DroneError("keep_out must be a list of zones")
    if len(value) > MAX_KEEP_OUT_ZONES:
        raise DroneError(
            f"keep_out is limited to {MAX_KEEP_OUT_ZONES} zones"
        )
    zones: List[Dict[str, Any]] = []
    seen_ids: set = set()
    for index, item in enumerate(value, 1):
        if not isinstance(item, Mapping):
            raise DroneError(
                f"keep-out zone {index} must be an object with lat, lon and radius_m"
            )
        extra = set(item) - {"id", "name", "lat", "lon", "radius_m"}
        if extra:
            raise DroneError(
                f"keep-out zone {index} has unknown fields: "
                + ", ".join(sorted(extra))
            )
        lat = _number(
            item.get("lat"),
            f"keep-out zone {index} latitude",
            minimum=-90.0,
            maximum=90.0,
        )
        lon = _number(
            item.get("lon"),
            f"keep-out zone {index} longitude",
            minimum=-180.0,
            maximum=180.0,
        )
        radius = _number(
            item.get("radius_m"),
            f"keep-out zone {index} radius_m",
            minimum=MIN_KEEP_OUT_RADIUS_M,
            maximum=MAX_KEEP_OUT_RADIUS_M,
        )
        name = _clean_keep_out_name(item.get("name"), index)
        raw_id = item.get("id")
        ident = ""
        if isinstance(raw_id, str):
            candidate = raw_id.strip()
            if (
                len(candidate) <= 40
                and re.fullmatch(r"zone-[a-z0-9]+", candidate)
                and candidate not in seen_ids
            ):
                ident = candidate
        while not ident or ident in seen_ids:
            ident = "zone-" + uuid.uuid4().hex[:10]
        seen_ids.add(ident)
        zones.append(
            {
                "id": ident,
                "name": name,
                "lat": round(lat, 7),
                "lon": round(lon, 7),
                "radius_m": round(radius, 1),
            }
        )
    return zones


def drone_person_rule(drone: Any) -> bool:
    """Return True when the drone's keep-back-from-people rule is on."""
    raw = drone.get("person_rule") if isinstance(drone, Mapping) else None
    return raw is True


def weather_multiplier(wind_mps: Any = DEFAULT_WIND_MPS, temp_c: Any = DEFAULT_TEMP_C) -> float:
    """Battery drain multiplier for wind and cold; 1.0 in calm, mild weather."""
    try:
        wind = float(wind_mps)
    except (TypeError, ValueError):
        wind = DEFAULT_WIND_MPS
    if not math.isfinite(wind) or wind < 0.0:
        wind = DEFAULT_WIND_MPS
    wind = min(wind, MAX_WIND_MPS)
    try:
        temp = float(temp_c)
    except (TypeError, ValueError):
        temp = DEFAULT_TEMP_C
    if not math.isfinite(temp):
        temp = DEFAULT_TEMP_C
    temp = max(MIN_TEMP_C, min(MAX_TEMP_C, temp))
    cold = max(0.0, BASE_TEMP_C - temp)
    return round(
        1.0
        + WIND_BATTERY_PERCENT_PER_MPS / 100.0 * wind
        + COLD_BATTERY_PERCENT_PER_DEGREE / 100.0 * cold,
        4,
    )


def _project_m(
    lat: float, lon: float, origin_lat: float, origin_lon: float
) -> Tuple[float, float]:
    """Local planar metres east and north of an origin point."""
    x = (
        math.radians(lon - origin_lon)
        * math.cos(math.radians(origin_lat))
        * EARTH_RADIUS_M
    )
    y = math.radians(lat - origin_lat) * EARTH_RADIUS_M
    return x, y


def _segment_distance_m(
    a_lat: float, a_lon: float, b_lat: float, b_lon: float, p_lat: float, p_lon: float
) -> float:
    """Approximate closest distance in metres from point p to segment ab."""
    ax, ay = _project_m(a_lat, a_lon, p_lat, p_lon)
    bx, by = _project_m(b_lat, b_lon, p_lat, p_lon)
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    if length_sq <= 0.0:
        return math.hypot(ax, ay)
    t = -(ax * dx + ay * dy) / length_sq
    t = max(0.0, min(1.0, t))
    return math.hypot(ax + t * dx, ay + t * dy)


def _keep_out_hit(
    waypoints: Sequence[Dict[str, float]],
    centre: Mapping[str, float],
    zones: Sequence[Mapping[str, Any]],
) -> Optional[Mapping[str, Any]]:
    """Return the first keep-out zone that any route leg enters, or None."""
    start = {"lat": float(centre["lat"]), "lon": float(centre["lon"])}
    route = [start] + [
        {"lat": float(point["lat"]), "lon": float(point["lon"])}
        for point in waypoints
    ] + [start]
    for zone in zones:
        for a, b in zip(route, route[1:]):
            gap = _segment_distance_m(
                a["lat"],
                a["lon"],
                b["lat"],
                b["lon"],
                float(zone["lat"]),
                float(zone["lon"]),
            )
            if gap < float(zone["radius_m"]):
                return zone
    return None


def _normalize_waypoints(waypoints: Any) -> List[Dict[str, float]]:
    if not isinstance(waypoints, (list, tuple)):
        raise DroneError("waypoints must be a non-empty list")
    if not waypoints:
        raise DroneError("waypoints must contain at least one point")
    if len(waypoints) > MAX_WAYPOINTS:
        raise DroneError(f"waypoints are limited to {MAX_WAYPOINTS} points")
    result: List[Dict[str, float]] = []
    for index, item in enumerate(waypoints, 1):
        if isinstance(item, dict):
            extra = set(item) - {"lat", "lon"}
            if extra:
                raise DroneError(f"waypoint {index} has unknown fields")
            lat_raw, lon_raw = item.get("lat"), item.get("lon")
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            lat_raw, lon_raw = item
        else:
            raise DroneError(
                f"waypoint {index} must be an object with lat and lon, or [lat, lon]"
            )
        lat = _number(lat_raw, f"waypoint {index} latitude", minimum=-90.0, maximum=90.0)
        lon = _number(lon_raw, f"waypoint {index} longitude", minimum=-180.0, maximum=180.0)
        result.append({"lat": round(lat, 7), "lon": round(lon, 7)})
    return result


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres between two WGS84 points."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def _mission_distance_m(waypoints: Sequence[Dict[str, float]]) -> float:
    total = 0.0
    for start, end in zip(waypoints, waypoints[1:]):
        total += haversine_m(start["lat"], start["lon"], end["lat"], end["lon"])
    return total


def _within_geofence(
    waypoints: Iterable[Dict[str, float]], geofence: Dict[str, Any]
) -> Tuple[bool, str]:
    center = geofence["center"]
    radius = geofence["radius_m"]
    for index, point in enumerate(waypoints, 1):
        distance = haversine_m(
            center["lat"], center["lon"], point["lat"], point["lon"]
        )
        if distance > radius:
            return (
                False,
                f"waypoint {index} is {distance:.0f} m from the geofence centre; "
                f"limit is {radius:.0f} m",
            )
    return True, "all waypoints are inside the geofence"


def _safe_payload_and_purpose(payload: Any, purpose: Any) -> Tuple[str, str]:
    if payload is None:
        payload_text = "camera"
    elif isinstance(payload, str):
        payload_text = payload.strip().lower()
    else:
        raise DroneError("payload must be text")
    if _HAZARD_WORDS.search(payload_text):
        raise DroneError(
            "weapon, explosive, poison, or harmful payloads are refused; this "
            "center is for safe inspection, mapping, education, and rescue work"
        )
    if payload_text not in SAFE_PAYLOADS:
        raise DroneError(
            "payload must be one of: " + ", ".join(item or "none" for item in SAFE_PAYLOADS)
        )
    purpose_text = _clean_text(purpose, "purpose", limit=160)
    if _HAZARD_WORDS.search(purpose_text):
        raise DroneError(
            "harmful, weapon, or attack missions are refused; choose a safe "
            "inspection, mapping, rescue, research, or education purpose"
        )
    return payload_text or "none", purpose_text


class DroneCenter:
    """Private local drone registry, mission planner, simulator, and log."""

    def __init__(self, root: Path, clock: Callable[[], float] = time.time) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._lock = threading.RLock()
        self.state_dir = self.root / STATE_DIRECTORY
        self.state_file = self.state_dir / STATE_FILENAME
        self.log_file = self.state_dir / LOG_FILENAME

    # -- storage ---------------------------------------------------------
    def _now(self) -> float:
        try:
            return float(self.clock())
        except (TypeError, ValueError):
            return time.time()

    def _check_paths(self) -> None:
        for path in (self.root / ".offgrid", self.state_dir, self.state_file, self.log_file):
            if is_link_like(path):
                raise DroneError(
                    f"drone state path is a link or junction; remove it first: {path}"
                )

    def _empty_state(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "drones": [],
            "missions": [],
            "telemetry": {},
        }

    def _load_locked(self) -> Dict[str, Any]:
        self._check_paths()
        if not self.state_file.exists():
            return self._empty_state()
        try:
            raw = self.state_file.read_text(encoding="utf-8")
        except OSError as exc:
            raise DroneError(f"drone state could not be read: {exc}") from exc
        try:
            data = json.loads(raw)
        except ValueError:
            # Preserve the unreadable file for a person to inspect, then
            # continue with an empty state instead of breaking the whole app.
            backup = self.state_file.with_name(self.state_file.name + ".corrupt")
            try:
                if is_link_like(backup):
                    raise DroneError("drone corrupt-state backup is a link or junction")
                write_private_text(backup, raw)
                self.state_file.unlink()
            except OSError as exc:
                raise DroneError(
                    "drone state is not valid JSON and could not be backed up: "
                    f"{exc}"
                ) from exc
            return self._empty_state()
        if not isinstance(data, dict) or data.get("version") != SCHEMA_VERSION:
            raise DroneError("drone state has an unexpected format or version")
        state = self._empty_state()
        drones = data.get("drones")
        if isinstance(drones, list):
            cleaned_drones: List[Dict[str, Any]] = []
            for item in drones[:MAX_DRONES]:
                if not isinstance(item, dict):
                    continue
                copied = dict(item)
                copied["capabilities"] = drone_capabilities(copied)
                try:
                    copied["keep_out"] = normalize_keep_out(copied.get("keep_out"))
                except DroneError:
                    copied["keep_out"] = []
                copied["person_rule"] = copied.get("person_rule") is True
                cleaned_drones.append(copied)
            state["drones"] = cleaned_drones
        missions = data.get("missions")
        if isinstance(missions, list):
            state["missions"] = [item for item in missions if isinstance(item, dict)][-MAX_MISSIONS:]
        telemetry = data.get("telemetry")
        if isinstance(telemetry, dict):
            clean_telemetry: Dict[str, Dict[str, Any]] = {}
            for key, value in telemetry.items():
                clean_value = _normalize_stored_telemetry(value)
                if clean_value is not None:
                    clean_telemetry[str(key)] = clean_value
            state["telemetry"] = clean_telemetry
        return state

    def _save_locked(self, state: Dict[str, Any]) -> None:
        self._check_paths()
        ensure_private_dir(self.state_dir)
        state["version"] = SCHEMA_VERSION
        state["drones"] = state.get("drones", [])[:MAX_DRONES]
        state["missions"] = state.get("missions", [])[-MAX_MISSIONS:]
        payload = json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        write_private_text(self.state_file, payload)
        harden_file(self.state_file)

    def _log_locked(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        self._check_paths()
        ensure_private_dir(self.state_dir)
        record = {
            "id": "log-" + uuid.uuid4().hex[:12],
            "at": self._now(),
            "kind": str(entry.get("kind") or "event")[:40],
            "detail": _clean_text(
                entry.get("detail") or "",
                "log detail",
                limit=300,
                allow_empty=True,
                redact=True,
            ),
        }
        for key in ("mode", "mission_id", "drone_id", "ok"):
            if key in entry:
                record[key] = entry[key]
        append_private_text(
            self.log_file, json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        )
        harden_file(self.log_file)
        self._trim_log_locked()
        return record

    def _trim_log_locked(self) -> None:
        try:
            lines = self.log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return
        if len(lines) <= MAX_LOG_LINES:
            return
        kept = lines[-MAX_LOG_LINES:]
        try:
            write_private_text(self.log_file, "\n".join(kept) + "\n")
        except OSError:
            pass

    def _find_drone(self, state: Dict[str, Any], drone_id: Any) -> Dict[str, Any]:
        ident = _clean_text(drone_id, "drone id", limit=80)
        for drone in state.get("drones", []):
            if drone.get("id") == ident:
                return drone
        raise DroneError(f"no saved drone with id {ident!r}")

    def _find_mission(self, state: Dict[str, Any], mission_id: Any) -> Dict[str, Any]:
        ident = _clean_text(mission_id, "mission id", limit=80)
        for mission in state.get("missions", []):
            if mission.get("id") == ident:
                return mission
        raise DroneError(f"no saved mission with id {ident!r}")

    # -- drone registry --------------------------------------------------
    def list_drones(self) -> List[Dict[str, Any]]:
        with self._lock:
            state = self._load_locked()
            return copy.deepcopy(sorted(state["drones"], key=lambda item: item.get("name", "").lower()))

    def get_drone(self, drone_id: Any) -> Dict[str, Any]:
        with self._lock:
            state = self._load_locked()
            return copy.deepcopy(self._find_drone(state, drone_id))

    def add_drone(
        self,
        name: Any,
        kind: Any = "simulator",
        endpoint: Any = "",
        serial: Any = "",
        camera_url: Any = "",
        notes: Any = "",
        geofence: Any = None,
        capabilities: Any = None,
        keep_out: Any = None,
        person_rule: Any = None,
    ) -> Dict[str, Any]:
        clean_keep_out = normalize_keep_out(keep_out)
        clean_person_rule = (
            False if person_rule is None else _bool(person_rule, "person_rule")
        )
        clean_name = _clean_text(name, "drone name", limit=80)
        clean_kind = _clean_text(kind or "simulator", "drone kind", limit=40).lower()
        if clean_kind not in DRONE_KINDS:
            raise DroneError(
                "drone kind must be one of: " + ", ".join(DRONE_KINDS)
            )
        record = {
            "id": "drone-" + uuid.uuid4().hex[:10],
            "name": clean_name,
            "kind": clean_kind,
            "endpoint": _normalize_lan_url(endpoint, "drone endpoint"),
            "serial": _clean_text(serial, "serial", limit=120, allow_empty=True),
            "camera_url": _normalize_lan_url(camera_url, "camera URL"),
            "notes": _clean_text(
                notes, "notes", limit=500, allow_empty=True, redact=True
            ),
            "geofence": _normalize_geofence(geofence),
            "capabilities": _normalize_capabilities(capabilities),
            "keep_out": clean_keep_out,
            "person_rule": clean_person_rule,
            "created_at": self._now(),
            "updated_at": self._now(),
        }
        with self._lock:
            state = self._load_locked()
            if len(state["drones"]) >= MAX_DRONES:
                raise DroneError(f"drone registry is full (maximum {MAX_DRONES} drones)")
            if any(
                str(item.get("name") or "").casefold() == clean_name.casefold()
                for item in state["drones"]
            ):
                raise DroneError(f"a drone named {clean_name!r} already exists")
            state["drones"].append(record)
            self._save_locked(state)
            self._log_locked(
                {
                    "kind": "drone_added",
                    "drone_id": record["id"],
                    "detail": f"added {clean_name} ({clean_kind})",
                }
            )
        return copy.deepcopy(record)

    def update_drone(self, drone_id: Any, **fields: Any) -> Dict[str, Any]:
        allowed = {
            "name",
            "kind",
            "endpoint",
            "serial",
            "camera_url",
            "notes",
            "geofence",
            "capabilities",
            "keep_out",
            "person_rule",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise DroneError("unknown drone fields: " + ", ".join(sorted(unknown)))
        with self._lock:
            state = self._load_locked()
            drone = self._find_drone(state, drone_id)
            updated = copy.deepcopy(drone)
            if "name" in fields:
                name = _clean_text(fields["name"], "drone name", limit=80)
                if any(
                    item.get("id") != drone["id"]
                    and str(item.get("name") or "").casefold() == name.casefold()
                    for item in state["drones"]
                ):
                    raise DroneError(f"a drone named {name!r} already exists")
                updated["name"] = name
            if "kind" in fields:
                kind = _clean_text(fields["kind"], "drone kind", limit=40).lower()
                if kind not in DRONE_KINDS:
                    raise DroneError(
                        "drone kind must be one of: " + ", ".join(DRONE_KINDS)
                    )
                updated["kind"] = kind
            if "endpoint" in fields:
                updated["endpoint"] = _normalize_lan_url(fields["endpoint"], "drone endpoint")
            if "serial" in fields:
                updated["serial"] = _clean_text(
                    fields["serial"], "serial", limit=120, allow_empty=True
                )
            if "camera_url" in fields:
                updated["camera_url"] = _normalize_lan_url(
                    fields["camera_url"], "camera URL"
                )
            if "notes" in fields:
                updated["notes"] = _clean_text(
                    fields["notes"], "notes", limit=500, allow_empty=True, redact=True
                )
            if "geofence" in fields:
                updated["geofence"] = _normalize_geofence(fields["geofence"])
            if "capabilities" in fields:
                updated["capabilities"] = _normalize_capabilities(fields["capabilities"])
            if "keep_out" in fields:
                updated["keep_out"] = normalize_keep_out(fields["keep_out"])
            if "person_rule" in fields:
                updated["person_rule"] = _bool(fields["person_rule"], "person_rule")
            updated["updated_at"] = self._now()
            for index, item in enumerate(state["drones"]):
                if item.get("id") == drone["id"]:
                    state["drones"][index] = updated
                    break
            self._save_locked(state)
            self._log_locked(
                {
                    "kind": "drone_updated",
                    "drone_id": updated["id"],
                    "detail": f"updated {updated['name']}",
                }
            )
            return copy.deepcopy(updated)

    def remove_drone(self, drone_id: Any) -> bool:
        with self._lock:
            state = self._load_locked()
            ident = _clean_text(drone_id, "drone id", limit=80)
            found = next((item for item in state["drones"] if item.get("id") == ident), None)
            if found is None:
                return False
            state["drones"] = [item for item in state["drones"] if item.get("id") != ident]
            state["missions"] = [
                item for item in state["missions"] if item.get("drone_id") != ident
            ]
            state["telemetry"].pop(ident, None)
            self._save_locked(state)
            self._log_locked(
                {
                    "kind": "drone_removed",
                    "drone_id": ident,
                    "detail": f"removed {found.get('name', ident)}",
                }
            )
            return True

    # -- telemetry -------------------------------------------------------
    def _default_telemetry(self) -> Dict[str, Any]:
        return {
            "battery_percent": 82.0,
            "gps_satellites": 10,
            "link_ok": True,
            "home_set": True,
            "altitude_m": 0.0,
            "distance_m": 0.0,
            "mode": "simulator",
            "source": "simulator",
        }

    def telemetry(self, drone_id: Any) -> Dict[str, Any]:
        fields = (
            "battery_percent",
            "gps_satellites",
            "link_ok",
            "home_set",
            "altitude_m",
            "distance_m",
        )
        with self._lock:
            state = self._load_locked()
            drone = self._find_drone(state, drone_id)
            stored = _normalize_stored_telemetry(state["telemetry"].get(drone["id"]))
            if drone["kind"] == "simulator":
                result = self._default_telemetry()
                if stored is not None:
                    result.update({key: stored[key] for key in fields if key in stored})
                result["mode"] = "simulator"
                result["source"] = "simulator"
                updated_at: Optional[float] = (
                    stored["updated_at"] if stored is not None else self._now()
                )
            elif (
                stored is not None
                and stored.get("mode") in ("live", "read-only")
                and stored.get("source") in ("live", "read-only")
            ):
                result = {key: stored[key] for key in fields}
                result["mode"] = stored["mode"]
                result["source"] = stored["source"]
                updated_at = stored["updated_at"]
            else:
                result = {key: None for key in fields}
                result.update({"link_ok": False, "home_set": False})
                result["mode"] = "unavailable"
                result["source"] = "unavailable"
                updated_at = None
            result.update(
                {
                    "drone_id": drone["id"],
                    "name": drone["name"],
                    "kind": drone["kind"],
                    "updated_at": updated_at,
                }
            )
            return copy.deepcopy(result)

    def set_simulated_telemetry(self, drone_id: Any, **values: Any) -> Dict[str, Any]:
        allowed = {
            "battery_percent",
            "gps_satellites",
            "link_ok",
            "home_set",
            "altitude_m",
            "distance_m",
        }
        unknown = set(values) - allowed
        if unknown:
            raise DroneError("unknown telemetry fields: " + ", ".join(sorted(unknown)))
        with self._lock:
            state = self._load_locked()
            drone = self._find_drone(state, drone_id)
            if drone["kind"] != "simulator":
                raise DroneError("simulated telemetry is only available for simulator drones")
            existing_saved = _normalize_stored_telemetry(state["telemetry"].get(drone["id"]))
            if existing_saved is not None and existing_saved.get("mode") in (
                "live",
                "read-only",
            ):
                raise DroneError("simulated telemetry cannot overwrite live telemetry")
            current = self.telemetry(drone["id"])
            if any(current.get(key) is None for key in ("battery_percent", "gps_satellites", "altitude_m", "distance_m")):
                for key, value in self._default_telemetry().items():
                    if current.get(key) is None:
                        current[key] = value
            updates: Dict[str, Any] = {}
            if "battery_percent" in values:
                updates["battery_percent"] = round(
                    _number(values["battery_percent"], "battery_percent", minimum=0.0, maximum=100.0),
                    1,
                )
            if "gps_satellites" in values:
                updates["gps_satellites"] = _integer(
                    values["gps_satellites"], "gps_satellites", minimum=0, maximum=40
                )
            if "link_ok" in values:
                updates["link_ok"] = _bool(values["link_ok"], "link_ok")
            if "home_set" in values:
                updates["home_set"] = _bool(values["home_set"], "home_set")
            if "altitude_m" in values:
                updates["altitude_m"] = round(
                    _number(values["altitude_m"], "altitude_m", minimum=0.0, maximum=1000.0),
                    1,
                )
            if "distance_m" in values:
                updates["distance_m"] = round(
                    _number(values["distance_m"], "distance_m", minimum=0.0, maximum=100000.0),
                    1,
                )
            merged = {
                key: current[key]
                for key in (
                    "battery_percent",
                    "gps_satellites",
                    "link_ok",
                    "home_set",
                    "altitude_m",
                    "distance_m",
                )
            }
            merged.update(updates)
            merged["mode"] = "simulator"
            merged["source"] = "simulator"
            merged["updated_at"] = self._now()
            state["telemetry"][drone["id"]] = merged
            self._save_locked(state)
            return self.telemetry(drone["id"])

    def check_link(
        self,
        drone_id: Any,
        opener: Optional[Any] = None,
        timeout: float = 2.0,
    ) -> Dict[str, Any]:
        """Read-only private-LAN health check. Never follows redirects."""
        with self._lock:
            drone = self.get_drone(drone_id)
        endpoint = str(drone.get("endpoint") or "")
        if not endpoint:
            return {
                "ok": False,
                "simulator_only": True,
                "detail": "no LAN endpoint saved; this drone is simulator only",
                "drone_id": drone["id"],
            }
        if not is_lan_url(endpoint):
            raise DroneError("drone endpoint is not a private LAN address")
        target = resolve_lan_url(endpoint)
        if target is None:
            raise DroneError("drone endpoint name does not resolve to a private LAN address")
        seconds = _number(timeout, "timeout", minimum=0.05, maximum=10.0)
        url = endpoint + "/health"
        request = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        if opener is None:
            opener = pinned_http_opener(target)
        try:
            response = opener.open(request, timeout=seconds)
            try:
                status = int(getattr(response, "status", 200))
                body = response.read(MAX_RESPONSE_BYTES + 1)
            finally:
                close = getattr(response, "close", None)
                if callable(close):
                    close()
        except urllib.error.HTTPError as exc:
            status = int(getattr(exc, "code", 0))
            try:
                exc.close()
            except Exception:
                pass
            return {
                "ok": False,
                "drone_id": drone["id"],
                "endpoint": endpoint,
                "status": status,
                "detail": f"drone endpoint answered HTTP {status}",
            }
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            reason = getattr(exc, "reason", exc)
            return {
                "ok": False,
                "drone_id": drone["id"],
                "endpoint": endpoint,
                "status": 0,
                "detail": f"drone endpoint did not answer: {reason}",
            }
        if len(body) > MAX_RESPONSE_BYTES:
            return {
                "ok": False,
                "drone_id": drone["id"],
                "endpoint": endpoint,
                "status": status,
                "detail": "drone endpoint answer was too large",
            }
        ok = 200 <= status < 300
        return {
            "ok": ok,
            "drone_id": drone["id"],
            "endpoint": endpoint,
            "status": status,
            "detail": "drone endpoint answered" if ok else f"drone endpoint answered HTTP {status}",
        }

    # -- mission planning ------------------------------------------------
    def plan_mission(
        self,
        drone_id: Any,
        waypoints: Any,
        altitude_m: Any = 30.0,
        speed_mps: Any = 5.0,
        purpose: Any = "inspection",
        payload: Any = "camera",
        geofence: Any = None,
        *,
        source: str = "manual",
        ai_plan: Optional[Mapping[str, Any]] = None,
        wind_mps: Any = None,
        temp_c: Any = None,
    ) -> Dict[str, Any]:
        clean_wind = round(
            _number(
                DEFAULT_WIND_MPS if wind_mps is None else wind_mps,
                "wind_mps",
                minimum=0.0,
                maximum=MAX_WIND_MPS,
            ),
            1,
        )
        clean_temp = round(
            _number(
                DEFAULT_TEMP_C if temp_c is None else temp_c,
                "temp_c",
                minimum=MIN_TEMP_C,
                maximum=MAX_TEMP_C,
            ),
            1,
        )
        multiplier = weather_multiplier(clean_wind, clean_temp)
        clean_waypoints = _normalize_waypoints(waypoints)
        clean_source = _clean_text(source, "mission source", limit=20).lower()
        if clean_source not in ("manual", "ai"):
            raise DroneError("mission source must be manual or ai")
        clean_ai_plan: Optional[Dict[str, Any]] = None
        if ai_plan is not None:
            if not isinstance(ai_plan, Mapping):
                raise DroneError("ai_plan must be an object")
            unknown_ai = set(ai_plan) - {"goal", "summary", "task_data", "planner"}
            if unknown_ai:
                raise DroneError(
                    "ai_plan has unknown fields: " + ", ".join(sorted(unknown_ai))
                )
            clean_ai_plan = {}
            for key, limit in (
                ("goal", 400),
                ("summary", 300),
                ("task_data", 300),
                ("planner", 80),
            ):
                if key in ai_plan:
                    clean_ai_plan[key] = _clean_text(
                        ai_plan.get(key),
                        f"ai_plan {key}",
                        limit=limit,
                        allow_empty=True,
                        redact=True,
                    )
        if clean_source == "ai" and clean_ai_plan is None:
            raise DroneError("an AI mission needs ai_plan details")
        altitude = round(
            _number(
                altitude_m,
                "altitude_m",
                minimum=MIN_ALTITUDE_M,
                maximum=MAX_ALTITUDE_M,
            ),
            1,
        )
        speed = round(
            _number(
                speed_mps,
                "speed_mps",
                minimum=MIN_SPEED_MPS,
                maximum=MAX_SPEED_MPS,
            ),
            2,
        )
        clean_payload, clean_purpose = _safe_payload_and_purpose(payload, purpose)
        with self._lock:
            state = self._load_locked()
            drone = self._find_drone(state, drone_id)
            fence = _normalize_geofence(geofence)
            if fence is None:
                fence = _normalize_geofence(drone.get("geofence"))
            if fence is None:
                first = clean_waypoints[0]
                fence = {
                    "center": {"lat": first["lat"], "lon": first["lon"]},
                    "radius_m": DEFAULT_GEOFENCE_RADIUS_M,
                }
            inside, detail = _within_geofence(clean_waypoints, fence)
            if not inside:
                raise DroneError("mission leaves the geofence: " + detail)
            zones = normalize_keep_out(drone.get("keep_out"))
            hit = _keep_out_hit(clean_waypoints, fence["center"], zones)
            if hit is not None:
                raise DroneError(
                    "the route passes through keep-out zone '" + str(hit["name"]) + "'"
                )
            distance = round(_mission_distance_m(clean_waypoints), 1)
            if distance > MAX_MISSION_DISTANCE_M:
                raise DroneError(
                    f"mission distance is {distance:.0f} m; the planning limit is "
                    f"{MAX_MISSION_DISTANCE_M:.0f} m"
                )
            seconds = round(distance / speed + HOVER_SECONDS, 1)
            battery = round(
                (
                    BATTERY_BASE_PERCENT
                    + BATTERY_PER_KM_PERCENT * (distance / 1000.0)
                    + BATTERY_PER_MINUTE_PERCENT * (seconds / 60.0)
                )
                * multiplier,
                1,
            )
            if battery > MAX_PLANNED_BATTERY_PERCENT:
                raise DroneError(
                    f"mission needs about {battery:.1f}% battery; the planning limit "
                    f"is {MAX_PLANNED_BATTERY_PERCENT:.0f}% so a safe reserve remains"
                )
            mission = {
                "id": "mission-" + uuid.uuid4().hex[:10],
                "drone_id": drone["id"],
                "drone_name": drone["name"],
                "waypoints": clean_waypoints,
                "waypoint_count": len(clean_waypoints),
                "altitude_m": altitude,
                "speed_mps": speed,
                "purpose": clean_purpose,
                "payload": clean_payload,
                "geofence": fence,
                "distance_m": distance,
                "estimated_seconds": seconds,
                "battery_estimate_percent": battery,
                "wind_mps": clean_wind,
                "temp_c": clean_temp,
                "battery_multiplier": multiplier,
                "safety": [
                    "This is a plan only. Check local drone laws, airspace, weather, "
                    "people, and property before any real flight.",
                    "Keep line of sight, a manual takeover path, and a tested "
                    "return-to-home point.",
                    "Keep the battery reserve and geofence limits; do not fly over "
                    "people or critical infrastructure.",
                ],
                "status": "planned",
                "source": clean_source,
                "created_at": self._now(),
            }
            if clean_ai_plan is not None:
                mission["ai_plan"] = clean_ai_plan
            state["missions"].append(mission)
            state["missions"] = state["missions"][-MAX_MISSIONS:]
            self._save_locked(state)
            self._log_locked(
                {
                    "kind": "mission_planned",
                    "mission_id": mission["id"],
                    "drone_id": drone["id"],
                    "detail": (
                        ("AI planned " if clean_source == "ai" else "planned ")
                        + f"{len(clean_waypoints)} waypoint(s), {distance:.0f} m, "
                        f"{battery:.1f}% battery estimate"
                    ),
                }
            )
            return copy.deepcopy(mission)

    def missions(self, drone_id: Optional[Any] = None) -> List[Dict[str, Any]]:
        with self._lock:
            state = self._load_locked()
            items = state["missions"]
            if drone_id is not None:
                ident = _clean_text(drone_id, "drone id", limit=80)
                items = [item for item in items if item.get("drone_id") == ident]
            return copy.deepcopy(list(items))

    def get_mission(self, mission_id: Any) -> Dict[str, Any]:
        with self._lock:
            state = self._load_locked()
            return copy.deepcopy(self._find_mission(state, mission_id))

    def record_autopilot(
        self,
        mission_id: Any,
        *,
        status: Optional[str] = None,
        report: Optional[Mapping[str, Any]] = None,
        detail: str = "",
        ok: bool = True,
        kind: str = "autofly",
    ) -> Optional[Dict[str, Any]]:
        """Save an autopilot report on a mission, or only add a log entry."""
        clean_kind = _clean_text(kind, "log kind", limit=40)
        if status is None and report is None:
            with self._lock:
                state = self._load_locked()
                mission = self._find_mission(state, mission_id)
                self._log_locked(
                    {
                        "kind": clean_kind,
                        "mission_id": mission["id"],
                        "drone_id": mission.get("drone_id"),
                        "ok": bool(ok),
                        "detail": detail or "autopilot event",
                    }
                )
            return None
        clean_status = _clean_text(status, "autopilot status", limit=40)
        if not isinstance(report, Mapping):
            raise DroneError("autopilot report must be an object")
        encoded = json.dumps(dict(report), ensure_ascii=False, sort_keys=True)
        if len(encoded) > MAX_AUTOPILOT_REPORT_CHARS:
            raise DroneError("autopilot report is too large")
        with self._lock:
            state = self._load_locked()
            mission = self._find_mission(state, mission_id)
            mission["status"] = clean_status
            mission["autofly"] = json.loads(encoded)
            mission["autofly_at"] = self._now()
            self._save_locked(state)
            self._log_locked(
                {
                    "kind": clean_kind,
                    "mode": str(report.get("mode") or "")[:20],
                    "mission_id": mission["id"],
                    "drone_id": mission.get("drone_id"),
                    "ok": bool(ok),
                    "detail": detail or "autopilot run",
                }
            )
            return copy.deepcopy(mission)

    def log_event(
        self,
        drone_id: Any,
        kind: Any,
        detail: Any = "",
        *,
        ok: bool = True,
        mission_id: Any = "",
        mode: Any = "",
    ) -> Dict[str, Any]:
        """Add one short, redacted entry to the local drone log for a saved drone."""
        if not isinstance(ok, bool):
            raise DroneError("ok must be true or false")
        clean_kind = _clean_text(kind, "log kind", limit=40)
        clean_mode = (
            _clean_text(mode, "log mode", limit=20, allow_empty=True) if mode else ""
        )
        clean_detail = _CONTROL.sub(" ", str(detail or "")).strip()
        if len(clean_detail) > 300:
            clean_detail = clean_detail[:299].rstrip() + "…"
        with self._lock:
            state = self._load_locked()
            drone = self._find_drone(state, drone_id)
            entry: Dict[str, Any] = {
                "kind": clean_kind,
                "drone_id": drone["id"],
                "ok": ok,
                "detail": clean_detail,
            }
            if clean_mode:
                entry["mode"] = clean_mode
            if mission_id:
                mission = self._find_mission(state, mission_id)
                entry["mission_id"] = mission["id"]
            return copy.deepcopy(self._log_locked(entry))

    # -- preflight -------------------------------------------------------
    def preflight(
        self,
        mission: Any,
        telemetry_override: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Check a mission.  ``telemetry_override`` is read-only input data.

        A read-only snapshot must supply the values it claims to use.  Missing
        critical fields are treated as failed checks instead of falling back
        to stored simulator values.
        """
        override: Optional[Dict[str, Any]] = None
        if telemetry_override is not None:
            if not isinstance(telemetry_override, Mapping):
                raise DroneError("telemetry_override must be an object")
            allowed_override = {
                "battery_percent",
                "gps_satellites",
                "link_ok",
                "home_set",
                "altitude_m",
                "distance_m",
            }
            unknown_override = sorted(set(telemetry_override) - allowed_override)
            if unknown_override:
                raise DroneError(
                    "unknown telemetry fields: " + ", ".join(unknown_override)
                )
            override = {}
            if "battery_percent" in telemetry_override:
                override["battery_percent"] = round(
                    _number(
                        telemetry_override["battery_percent"],
                        "battery_percent",
                        minimum=0.0,
                        maximum=100.0,
                    ),
                    1,
                )
            if "gps_satellites" in telemetry_override:
                override["gps_satellites"] = _integer(
                    telemetry_override["gps_satellites"],
                    "gps_satellites",
                    minimum=0,
                    maximum=40,
                )
            if "link_ok" in telemetry_override:
                override["link_ok"] = _bool(
                    telemetry_override["link_ok"], "link_ok"
                )
            if "home_set" in telemetry_override:
                override["home_set"] = _bool(
                    telemetry_override["home_set"], "home_set"
                )
            if "altitude_m" in telemetry_override:
                override["altitude_m"] = round(
                    _number(
                        telemetry_override["altitude_m"],
                        "altitude_m",
                        minimum=0.0,
                        maximum=1000.0,
                    ),
                    1,
                )
            if "distance_m" in telemetry_override:
                override["distance_m"] = round(
                    _number(
                        telemetry_override["distance_m"],
                        "distance_m",
                        minimum=0.0,
                        maximum=100000.0,
                    ),
                    1,
                )
            if not override:
                raise DroneError("telemetry_override has no fields")
        with self._lock:
            state = self._load_locked()
            if isinstance(mission, str):
                record = copy.deepcopy(self._find_mission(state, mission))
            elif isinstance(mission, dict):
                record = copy.deepcopy(mission)
            else:
                raise DroneError("mission must be a saved mission id or mission object")
            mission_id = str(record.get("id") or "")
            checks: List[Dict[str, Any]] = []

            def add(check_id: str, label: str, ok: bool, detail: str) -> None:
                checks.append(
                    {
                        "id": check_id,
                        "label": label,
                        "ok": bool(ok),
                        "detail": str(detail)[:300],
                    }
                )

            drone_id = record.get("drone_id")
            drone = None
            try:
                drone = self._find_drone(state, drone_id)
                add("drone", "Saved drone", True, f"{drone['name']} ({drone['kind']})")
            except (DroneError, TypeError, ValueError) as exc:
                add("drone", "Saved drone", False, str(exc))

            # Validate payload and purpose again even for an imported plan.
            try:
                _safe_payload_and_purpose(record.get("payload"), record.get("purpose"))
                add("payload", "Safe purpose and payload", True, "allowed non-harmful mission")
            except DroneError as exc:
                add("payload", "Safe purpose and payload", False, str(exc))

            try:
                waypoints = _normalize_waypoints(record.get("waypoints"))
                altitude = _number(
                    record.get("altitude_m"),
                    "altitude_m",
                    minimum=MIN_ALTITUDE_M,
                    maximum=MAX_ALTITUDE_M,
                )
                speed = _number(
                    record.get("speed_mps"),
                    "speed_mps",
                    minimum=MIN_SPEED_MPS,
                    maximum=MAX_SPEED_MPS,
                )
                fence = _normalize_geofence(record.get("geofence"), allow_none=False)
                inside, detail = _within_geofence(waypoints, fence)
                add("geofence", "Geofence", inside, detail)
                if drone is None:
                    add(
                        "keep_out",
                        "Keep-out zones",
                        False,
                        "keep-out zones could not be checked without a saved drone",
                    )
                else:
                    try:
                        zones = normalize_keep_out(drone.get("keep_out"))
                    except DroneError:
                        zones = []
                    hit = _keep_out_hit(waypoints, fence["center"], zones)
                    if hit is not None:
                        add(
                            "keep_out",
                            "Keep-out zones",
                            False,
                            "route passes through keep-out zone '"
                            + str(hit["name"])
                            + "'",
                        )
                    elif zones:
                        add(
                            "keep_out",
                            "Keep-out zones",
                            True,
                            f"route stays clear of {len(zones)} keep-out zone(s).",
                        )
                    else:
                        add(
                            "keep_out",
                            "Keep-out zones",
                            True,
                            "No keep-out zones are set.",
                        )
                distance = round(_mission_distance_m(waypoints), 1)
                add(
                    "route_limits",
                    "Altitude, speed and route limits",
                    True,
                    f"altitude {altitude:g} m, speed {speed:g} m/s, "
                    f"{len(waypoints)} waypoint(s), {distance:.0f} m",
                )
                add(
                    "distance",
                    "Maximum route distance",
                    distance <= MAX_MISSION_DISTANCE_M,
                    f"{distance:.0f} m of {MAX_MISSION_DISTANCE_M:.0f} m limit",
                )
                raw_wind = record.get("wind_mps", DEFAULT_WIND_MPS)
                raw_temp = record.get("temp_c", DEFAULT_TEMP_C)
                weather_factor = weather_multiplier(
                    DEFAULT_WIND_MPS if raw_wind is None else raw_wind,
                    DEFAULT_TEMP_C if raw_temp is None else raw_temp,
                )
                battery_estimate = round(
                    (
                        BATTERY_BASE_PERCENT
                        + BATTERY_PER_KM_PERCENT * (distance / 1000.0)
                        + BATTERY_PER_MINUTE_PERCENT
                        * ((distance / speed + HOVER_SECONDS) / 60.0)
                    )
                    * weather_factor,
                    1,
                )
            except (DroneError, TypeError, ValueError) as exc:
                waypoints = []
                battery_estimate = MAX_PLANNED_BATTERY_PERCENT
                add("geofence", "Geofence", False, str(exc))
                add("keep_out", "Keep-out zones", False, "route could not be checked")
                add("route_limits", "Altitude, speed and route limits", False, str(exc))
                add("distance", "Maximum route distance", False, "route could not be checked")

            telemetry_source = "unavailable"
            if drone is not None:
                telemetry: Optional[Dict[str, Any]] = None
                if override is not None:
                    # Use only the read-only snapshot.  A missing critical
                    # field fails its check; it must not fall back to the
                    # simulator's stored defaults.
                    telemetry = {
                        "battery_percent": 0.0,
                        "gps_satellites": 0,
                        "link_ok": False,
                        "home_set": False,
                        "altitude_m": 0.0,
                        "distance_m": 0.0,
                    }
                    telemetry.update(override)
                    telemetry_source = "read-only"
                else:
                    candidate = self.telemetry(drone["id"])
                    if drone["kind"] == "simulator":
                        telemetry = candidate
                        telemetry_source = "saved"
                    elif (
                        candidate.get("mode") in ("live", "read-only")
                        and candidate.get("battery_percent") is not None
                    ):
                        telemetry = candidate
                        telemetry_source = "saved"
                if telemetry is not None:
                    needed = battery_estimate + MIN_BATTERY_RESERVE_PERCENT
                    battery = float(telemetry["battery_percent"])
                    weather_note = ""
                    try:
                        if weather_factor > 1.0:
                            weather_note = (
                                " (weather factor x"
                                f"{weather_factor:.2f} for wind {float(raw_wind):g} m/s, "
                                f"{float(raw_temp):g} C)"
                            )
                    except (TypeError, ValueError, NameError):
                        weather_note = ""
                    add(
                        "battery",
                        "Battery and reserve",
                        battery >= needed,
                        f"{battery:.1f}% available; mission needs about "
                        f"{battery_estimate:.1f}% plus {MIN_BATTERY_RESERVE_PERCENT:.0f}% reserve"
                        + weather_note,
                    )
                    add(
                        "link",
                        "Control link",
                        bool(telemetry["link_ok"]),
                        "link is up" if telemetry["link_ok"] else "control link is down",
                    )
                    satellites = int(telemetry["gps_satellites"])
                    add(
                        "gps",
                        "GPS satellites",
                        satellites >= MIN_GPS_SATELLITES,
                        f"{satellites} satellite(s); need at least {MIN_GPS_SATELLITES}",
                    )
                    add(
                        "home",
                        "Home point",
                        bool(telemetry["home_set"]),
                        "home point is set" if telemetry["home_set"] else "home point is not set",
                    )
                    add(
                        "failsafe",
                        "Failsafe and return-to-home",
                        bool(telemetry["home_set"]),
                        "confirm return-to-home height and failsafe behaviour in the "
                        "real controller before flight",
                    )
                else:
                    detail = (
                        "valid live telemetry is required for a real drone; "
                        "provide a read-only snapshot or use a simulator"
                    )
                    for check_id, label in (
                        ("battery", "Battery and reserve"),
                        ("link", "Control link"),
                        ("gps", "GPS satellites"),
                        ("home", "Home point"),
                        ("failsafe", "Failsafe and return-to-home"),
                    ):
                        add(check_id, label, False, detail)
            else:
                for check_id, label in (
                    ("battery", "Battery and reserve"),
                    ("link", "Control link"),
                    ("gps", "GPS satellites"),
                    ("home", "Home point"),
                    ("failsafe", "Failsafe and return-to-home"),
                ):
                    add(check_id, label, False, "telemetry unavailable without a saved drone")

            ok = all(item["ok"] for item in checks)
            return {
                "ok": ok,
                "mission_id": mission_id,
                "drone_id": drone_id if isinstance(drone_id, str) else "",
                "telemetry_source": telemetry_source,
                "checks": checks,
                "generated_at": self._now(),
                "message": (
                    "preflight passed; ready for simulation"
                    if ok
                    else "preflight failed; fix the failed checks before flight"
                ),
            }

    # -- execution -------------------------------------------------------
    def execute_mission(
        self,
        mission_id: Any,
        confirm: bool = False,
        adapter: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ) -> Dict[str, Any]:
        if adapter is not None and not callable(adapter):
            raise DroneError("adapter must be callable or None")
        if not isinstance(confirm, bool):
            raise DroneError("confirm must be true or false")
        with self._lock:
            state = self._load_locked()
            mission = self._find_mission(state, mission_id)
            report = self.preflight(mission)
            if not report["ok"]:
                self._log_locked(
                    {
                        "kind": "execute_blocked",
                        "mission_id": mission["id"],
                        "drone_id": mission["drone_id"],
                        "ok": False,
                        "detail": "preflight failed",
                    }
                )
                return {
                    "ok": False,
                    "mode": "blocked",
                    "mission_id": mission["id"],
                    "preflight": report,
                    "message": "Preflight checks failed; the mission was not run.",
                }
            if adapter is not None and confirm is True:
                mode = "adapter"
            elif adapter is not None:
                mode = "dry-run"
            else:
                mode = "simulator"
            drone_record = self._find_drone(state, mission["drone_id"])
            if mode != "adapter" and drone_record["kind"] != "simulator":
                raise DroneError(
                    "real drones can only run with an explicit confirmed adapter"
                )
            if mode == "adapter":
                snapshot = copy.deepcopy(mission)
                try:
                    result = adapter(snapshot)
                except Exception as exc:  # noqa: BLE001 - reported to the caller
                    self._log_locked(
                        {
                            "kind": "execute_failed",
                            "mode": mode,
                            "mission_id": mission["id"],
                            "drone_id": mission["drone_id"],
                            "ok": False,
                            "detail": f"adapter failed: {exc}",
                        }
                    )
                    raise DroneError(f"drone adapter failed: {exc}") from exc
                outcome = result if isinstance(result, dict) else {"result": result}
                mission["status"] = "executed"
                mission["executed_at"] = self._now()
                self._save_locked(state)
                self._log_locked(
                    {
                        "kind": "execute_adapter",
                        "mode": mode,
                        "mission_id": mission["id"],
                        "drone_id": mission["drone_id"],
                        "ok": True,
                        "detail": "mission sent to the explicit local adapter",
                    }
                )
                return {
                    "ok": True,
                    "mode": mode,
                    "mission_id": mission["id"],
                    "preflight": report,
                    "outcome": copy.deepcopy(outcome),
                    "message": "Mission passed to the explicit local adapter.",
                }

            telemetry = self.telemetry(mission["drone_id"])
            battery_before = float(telemetry["battery_percent"])
            needed = float(mission.get("battery_estimate_percent") or 0.0)
            battery_after = round(max(0.0, battery_before - needed), 1)
            distance = float(mission.get("distance_m") or 0.0)
            outcome = {
                "simulated": True,
                "waypoints_reached": int(mission.get("waypoint_count") or len(mission["waypoints"])),
                "distance_m": distance,
                "estimated_seconds": float(mission.get("estimated_seconds") or 0.0),
                "battery_before_percent": battery_before,
                "battery_after_percent": battery_after,
                "battery_used_percent": needed,
                "returned_home": True,
            }
            mission["status"] = "simulated" if mode == "simulator" else "dry-run"
            mission["simulated_at"] = self._now()
            if mode == "simulator":
                merged = state["telemetry"].get(mission["drone_id"])
                if not isinstance(merged, dict):
                    merged = {
                        "battery_percent": battery_before,
                        "gps_satellites": int(telemetry["gps_satellites"]),
                        "link_ok": bool(telemetry["link_ok"]),
                        "home_set": bool(telemetry["home_set"]),
                    }
                merged["battery_percent"] = battery_after
                merged["distance_m"] = round(
                    float(telemetry.get("distance_m") or 0.0) + distance, 1
                )
                merged["altitude_m"] = 0.0
                merged["mode"] = "simulator"
                merged["source"] = "simulator"
                merged["updated_at"] = self._now()
                state["telemetry"][mission["drone_id"]] = merged
            self._save_locked(state)
            self._log_locked(
                {
                    "kind": "execute_simulated",
                    "mode": mode,
                    "mission_id": mission["id"],
                    "drone_id": mission["drone_id"],
                    "ok": True,
                    "detail": (
                        f"simulated {outcome['waypoints_reached']} waypoint(s), "
                        f"{distance:.0f} m, battery left {battery_after:.1f}%"
                    ),
                }
            )
            return {
                "ok": True,
                "mode": mode,
                "mission_id": mission["id"],
                "preflight": report,
                "outcome": outcome,
                "message": (
                    "Simulated locally; no real drone was contacted."
                    if mode == "simulator"
                    else "Dry run only; no real drone was contacted."
                ),
            }

    # -- logs and reset --------------------------------------------------
    def mission_log(self, limit: int = MAX_LOG_READ) -> List[Dict[str, Any]]:
        count = _integer(limit, "log limit", minimum=1, maximum=MAX_LOG_LINES)
        with self._lock:
            self._check_paths()
            if not self.log_file.is_file():
                return []
            try:
                lines = self.log_file.read_text(
                    encoding="utf-8", errors="replace"
                ).splitlines()
            except OSError as exc:
                raise DroneError(f"drone log could not be read: {exc}") from exc
        entries: List[Dict[str, Any]] = []
        for line in reversed(lines):
            if len(entries) >= count:
                break
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                entries.append(item)
        return entries

    def reset(self, confirm: bool = False) -> Dict[str, Any]:
        if confirm is not True:
            raise DroneError("confirm must be true to erase all saved drone data")
        with self._lock:
            state = self._load_locked()
            counts = {
                "drones": len(state["drones"]),
                "missions": len(state["missions"]),
                "telemetry": len(state["telemetry"]),
            }
            self._save_locked(self._empty_state())
            self._check_paths()
            for path in (self.state_file, self.log_file):
                if path.is_file():
                    try:
                        path.unlink()
                    except OSError as exc:
                        raise DroneError(f"could not erase drone state: {exc}") from exc
            return {"ok": True, "deleted": counts}


__all__ = [
    "DroneCenter",
    "DroneError",
    "drone_person_rule",
    "normalize_keep_out",
    "weather_multiplier",
    "MAX_KEEP_OUT_ZONES",
    "MIN_KEEP_OUT_RADIUS_M",
    "MAX_KEEP_OUT_RADIUS_M",
    "MAX_WIND_MPS",
    "MIN_TEMP_C",
    "MAX_TEMP_C",
    "DRONE_KINDS",
    "DRONE_CAPABILITIES",
    "SAFE_PAYLOADS",
    "MAX_ALTITUDE_M",
    "MAX_SPEED_MPS",
    "MAX_MISSION_DISTANCE_M",
    "MIN_BATTERY_RESERVE_PERCENT",
    "MAX_PLANNED_BATTERY_PERCENT",
    "MAX_AUTOPILOT_REPORT_CHARS",
    "contains_harmful_text",
    "drone_capabilities",
    "haversine_m",
]
