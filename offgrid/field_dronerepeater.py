"""Drone Repeater Deployment Simulator.

A local what-if tool for dropping a Meshtastic or MeshCore repeater node on a
treetop or mast with a drone.  It is a simulation only:

* no drone is owned, flown or controlled, and no payload is released;
* no GPS receiver, radio, weather feed or network is used;
* flight path, wind, battery, link loss and failsafe results come from simple
  arithmetic and fixed simulation defaults, not from aircraft maker limits;
* GPS must never be the only navigation.  A plan needs at least one non-GPS
  fallback (optical flow, landmarks or mesh ranging), and GPS loss can be
  simulated for any phase;
* a plan keeps the site inside a geofence around launch.  A simulated
  geofence excursion is held at the boundary and starts the failsafe;
* every failsafe records an explicit return-to-home or land-in-place decision,
  and a simulated landing away from launch writes a retrieval marker;
* no simulated flight launches or moves without a recorded human launch
  confirmation.  There is no autonomous pursuit, following or tracking;
* the ``part-107`` action gives a plain Part 107 guidance flow.  Work or
  business use needs Part 107 even when the drone weighs under 250 grams;
* state stays under ``.offgrid/field/`` in the workspace and is unencrypted.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_p5common import (
    fail,
    finite_number,
    log_event,
    new_id,
    print_json,
    safety_block,
    safety_lines,
    save_state,
    stamp,
)
from .field_r13common import (
    clean,
    load_state as load_strict_state,
    parse_stamp,
    rows,
    state_file,
)
from .field_r8common import reject_contact_text
from .field_sources import source_records
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, mode_of
from .private_state import iso_stamp, parse_iso_stamp

STATE_FILENAME = "drone-repeater.json"
ARCHIVE_FILENAME = "drone-repeater-archive.json"
SCHEMA_VERSION = 1
MAX_PLANS = 200
MAX_RUNS = 500
MAX_CHECKINS = 2000
MAX_MARKERS = 500
MAX_SURVEYS = 200
MAX_DROP_ZONES = 200
MAX_NAME = 120
MAX_NOTE = 400
MAX_CHECKIN_NOTE = 300

PREFLIGHT_CHECKS: Tuple[Tuple[str, str, str], ...] = (
    ("plan_and_limits", "check_plan_limits", "plan and limits"),
    ("measured_wind_and_gust", "check_wind_gust", "measured wind and gust"),
    ("airspace", "check_airspace", "airspace"),
    ("people_and_drop_zone", "check_people_drop_zone", "people and drop zone"),
    ("payload_and_mount_secure", "check_payload_mount", "payload and mount secure"),
    ("battery_level", "check_battery", "battery level"),
    ("failsafe_set", "check_failsafe", "failsafe set"),
)
LAUNCH_CONFIRM_TTL_SECONDS = 15 * 60
WIND_DIRECTIONS = ("steady", "headwind", "tailwind", "crosswind")
SURVEY_HEALTH = ("good", "fair", "poor", "unknown")
RADIO_PRESETS: Dict[str, float] = {
    "short-fast": 2.0,
    "medium-fast": 5.0,
    "long-fast": 8.0,
    "long-slow": 12.0,
}
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp")
MAX_PHOTO_BYTES = 10 * 1024 * 1024
PHOTO_SUBDIRECTORY = "drone-repeater/photos"
CHECKIN_OVERDUE_SECONDS = 24 * 3600
MIN_CLEAR_DROP_RADIUS_M = 10.0
COLD_WEATHER_THRESHOLD_C = 10.0
COLD_WEATHER_PENALTY_PER_C_PCT = 0.5
MAX_COLD_WEATHER_PENALTY_PCT = 20.0
MAX_WIND_UNCERTAINTY_MPS = 10.0
MAX_HOVER_UNCERTAINTY_S = 60.0
MAX_BATTERY_UNCERTAINTY_PCT = 50.0

STRUCTURES = ("tree", "mast")
RADIOS = ("meshtastic", "meshcore")
NAV_FALLBACKS = ("optical-flow", "landmark", "mesh")
FAILSAFES = ("return", "land")
FAULTS = ("none", "link-loss", "low-battery", "gps-loss", "gust", "geofence")
FAULT_PHASES = ("outbound", "site", "return")
PART_107_PURPOSES = ("business", "recreational", "unsure")
PART_107_ANSWERS = ("yes", "no", "unknown")
LAUNCH_CONFIRM_KINDS = ("deploy", "retrieve")

MIN_DISTANCE_M = 20.0
MAX_DISTANCE_M = 5000.0
MIN_MOUNT_HEIGHT_M = 2.0
MAX_MOUNT_HEIGHT_M = 60.0
MIN_CRUISE_ALT_M = 5.0
MAX_CRUISE_ALT_M = 120.0
MIN_RELEASE_ALT_M = 1.0
MIN_RELEASE_CLEARANCE_M = 2.0
RELEASE_CLEARANCE_DEFAULT_M = 4.0
MIN_CRUISE_SPEED_MPS = 2.0
MAX_CRUISE_SPEED_MPS = 20.0
MIN_CLIMB_SPEED_MPS = 0.5
MAX_CLIMB_SPEED_MPS = 8.0
MIN_WIND_LIMIT_MPS = 1.0
MAX_WIND_LIMIT_MPS = 20.0
MIN_GUST_LIMIT_MPS = 2.0
MAX_GUST_LIMIT_MPS = 25.0
MIN_RESERVE_PCT = 5.0
MAX_RESERVE_PCT = 50.0
MIN_LOW_BATTERY_PCT = 6.0
MAX_LOW_BATTERY_PCT = 90.0
MIN_HOVER_S = 5.0
MAX_HOVER_S = 120.0
MIN_LINK_TIMEOUT_S = 1.0
MAX_LINK_TIMEOUT_S = 60.0
MAX_LANDMARKS = 20
MAX_MESH_RELAYS = 20
MAX_SIM_WIND_MPS = 30.0
MAX_SIM_GUST_MPS = 40.0
MAX_HOPS = 8
GEOFENCE_MIN_MARGIN_M = 25.0
GEOFENCE_MAX_M = 6000.0
DEFAULT_GEOFENCE_MARGIN_M = 100.0
MIN_WEIGHT_G = 1.0
MAX_WEIGHT_G = 50000.0
PART_107_REGISTRATION_EXEMPTION_G = 250.0
PART_107_SMALL_UAS_LIMIT_G = 24947.6
PART_107_MAX_ALTITUDE_FT = 400.0

DEFAULT_CRUISE_ALT_M = 35.0
DEFAULT_MOUNT_HEIGHT_M = 12.0
DEFAULT_DISTANCE_M = 300.0
DEFAULT_CRUISE_SPEED_MPS = 8.0
DEFAULT_CLIMB_SPEED_MPS = 3.0
DEFAULT_WIND_LIMIT_MPS = 8.0
DEFAULT_GUST_LIMIT_MPS = 11.0
DEFAULT_RESERVE_PCT = 20.0
DEFAULT_LOW_BATTERY_MARGIN_PCT = 8.0
DEFAULT_LINK_TIMEOUT_S = 5.0
DEFAULT_HOVER_S = 20.0
DEFAULT_LANDMARKS = 3
DEFAULT_MESH_RELAYS = 2
DEFAULT_SIM_WIND_MPS = 3.0
DEFAULT_SIM_GUST_MARGIN_MPS = 2.0
DEFAULT_SIM_BATTERY_PCT = 80.0

# Simulation defaults only.  They are simple arithmetic weights, not the
# limits of any real aircraft or battery.
BATTERY_TAKEOFF_PCT = 2.0
BATTERY_CRUISE_PCT_PER_M = 0.010
BATTERY_CLIMB_PCT_PER_M = 0.020
BATTERY_DESCENT_PCT_PER_M = 0.005
BATTERY_HOVER_PCT_PER_S = 0.040
BATTERY_RELEASE_PCT = 1.0
BATTERY_PICKUP_PCT = 1.0
BATTERY_LAND_PCT = 0.5
WIND_ENERGY_DIVISOR = 20.0
WIND_SPEED_FACTOR = 0.4

# Fallback navigation limits used by the simulation.
OPTICAL_FLOW_MAX_ALT_M = 15.0
OPTICAL_FLOW_MAX_WIND_MPS = 6.0
MESH_NAV_MAX_DISTANCE_M = 1000.0

SOURCE_IDS: Tuple[str, ...] = (
    "faa-drones",
    "faa-recreational-flyers",
    "faa-part-107",
    "faa-register-drone",
    "ecfr-part-107-23",
    "nws-wind",
    "fcc-rf-safety",
)

PART_107_SOURCE_IDS: Tuple[str, ...] = (
    "faa-part-107",
    "faa-register-drone",
    "ecfr-part-107-23",
    "faa-drones",
    "faa-recreational-flyers",
)

LIMITS = (
    "Drone Repeater Deployment Simulator is a local what-if simulation. It does "
    "not own, fly, arm, release or control a drone, does not use a real GPS "
    "receiver or radio, and has never been tested with Meshtastic, MeshCore or "
    "any aircraft. Flight path, wind, battery, link loss and failsafe results "
    "come from simple arithmetic and fixed simulation defaults, not from "
    "aircraft maker limits, weather data or flight tests. It refuses plans "
    "without at least one non-GPS navigation fallback, but a fallback choice is "
    "only a simulation. It enforces a geofence around launch in the simulation, "
    "records a return-to-home or land-in-place decision for each failsafe, and "
    "needs a recorded human launch confirmation before a simulated flight can "
    "launch or move, with named preflight checks. It has no autonomous "
    "pursuit, following or tracking. The part-107 guidance is general "
    "information, not legal advice, flight approval or FAA authorization. Do "
    "not use it as a preflight checklist or flight authorization. Data stays "
    "local and unencrypted; the privacy action reports local file permissions "
    "and retention options."
)

PART_107_LIMITS = (
    "The part-107 action is a local guidance wizard, not legal advice, flight "
    "approval or FAA authorization. It uses fixed rules of thumb from the FAA "
    "and eCFR sources listed in its output. It does not check current airspace, "
    "TFRs, NOTAMs, weather, local laws or your aircraft, and it does not fly, "
    "track or control anything. Rules change; check the FAA sources and get "
    "expert help before any real flight."
)

PRIVACY_NOTE = (
    "Site labels, plan notes, simulation runs and simulated check-ins stay on "
    "this machine. No account, cloud service, telemetry, GPS or location "
    "sharing is used. Site labels refuse addresses, coordinates, email "
    "addresses, phone numbers and web links."
)

SAFETY = safety_block(
    "drone_repeater_drop_simulation_only",
    why=(
        "This tool is a simulation only. It does not own, fly or control a "
        "drone, does not release hardware and does not use a radio. A real "
        "drone drop can cut people with rotors, drop a heavy node, start a "
        "battery fire and break airspace or radio rules. Wind, battery and "
        "link estimates here are simple simulation defaults, not the limits of "
        "any real aircraft."
    ),
    recognize=(
        "Any plan to fly a real drone to hang a repeater node; flight near "
        "people, roads, buildings, power lines or aircraft; wind or gusts "
        "rising; a low battery; loss of the control link or GPS; a heavy or "
        "loose payload; a tree or mast near wires; flying at night or beyond "
        "visual line of sight."
    ),
    safe_procedure=(
        "Keep this tool as a simulation and planning aid only. Before any real "
        "flight, follow FAA rules: register a drone of 250 grams or more for "
        "recreational flight, and register every drone flown under Part 107, "
        "even one under 250 grams; take and carry the TRUST test for "
        "recreational flight; use Part 107 for any work or business flight, "
        "even with a drone under 250 grams, with a remote pilot certificate; "
        "keep the drone in visual line of sight or use a visual observer; "
        "stay at or below 400 feet in Class G airspace; get FAA authorization "
        "in controlled airspace; and broadcast Remote ID when required. Under "
        "Part 107, do not fly over people without a compliant aircraft or a "
        "waiver, and do not drop an object in a way that creates an undue "
        "hazard to persons or property. Get an FAA waiver for limits such as "
        "beyond visual line of sight when required. Run the part-107 action "
        "for a guidance flow, not legal advice. Check current wind, gusts and "
        "airspace before flight. Use a tested preflight checklist and the "
        "aircraft maker's wind, battery and payload limits, not the defaults "
        "in this simulator. Keep people clear of the flight path and drop "
        "zone. Plan a landing spot away from wires and people. Use a second, "
        "non-GPS navigation method such as optical flow, known landmarks or "
        "mesh ranging; do not depend on GPS alone. A repeater node must "
        "follow local radio rules and its antenna must stay clear of power "
        "lines."
    ),
    stop_and_get_help=(
        "Stop for any injury, rotor strike, fire, smoke, swelling battery, "
        "lost aircraft or aircraft near other aircraft. Call local emergency "
        "services for an injury or fire and move people away from a burning or "
        "smoking battery. Report an aircraft emergency or near miss to local "
        "authorities and follow FAA reporting rules."
    ),
    source_ids=SOURCE_IDS,
)


class DroneRepeaterError(ValueError):
    """A plain-language simulator input or state problem."""


class DroneRepeaterRefused(DroneRepeaterError):
    """An action was refused to keep limits, caps or the simulation honest."""


def _text(value: Any, label: str, *, limit: int, allow_empty: bool = False) -> str:
    try:
        text = clean(value, limit)
    except ValueError:
        raise DroneRepeaterError(
            f"{label} is too long; the maximum is {limit} characters and nothing was changed"
        ) from None
    if not text and not allow_empty:
        raise DroneRepeaterError(f"{label} is required")
    return text


def _number(value: Any, label: str, *, minimum: float, maximum: float) -> float:
    parsed = finite_number(value, label, error_cls=DroneRepeaterError)
    if parsed < minimum or parsed > maximum:
        raise DroneRepeaterError(
            f"{label} must be between {minimum:g} and {maximum:g}"
        )
    return parsed


def _integer(value: Any, label: str, *, minimum: int, maximum: int) -> int:
    parsed = finite_number(value, label, error_cls=DroneRepeaterError)
    if not parsed.is_integer():
        raise DroneRepeaterError(f"{label} must be a whole number")
    number = int(parsed)
    if number < minimum or number > maximum:
        raise DroneRepeaterError(
            f"{label} must be between {minimum} and {maximum}"
        )
    return number


def _choice(value: Any, label: str, choices: Sequence[str]) -> str:
    text = _text(value, label, limit=40).lower()
    if text not in choices:
        raise DroneRepeaterError(
            f"{label} must be one of: " + ", ".join(choices)
        )
    return text


def _flag(value: Any, label: str) -> bool:
    text = _text(value, label, limit=20).lower()
    if text in ("yes", "y", "true", "1"):
        return True
    if text in ("no", "n", "false", "0"):
        return False
    raise DroneRepeaterError(f"{label} must be yes or no")


def _fallbacks(value: Any) -> List[str]:
    """Parse nav fallbacks and refuse a GPS-only navigation design."""
    if isinstance(value, (list, tuple)):
        raw = [str(item) for item in value]
    else:
        raw = str(value if value is not None else "").split(",")
    modes: List[str] = []
    for item in raw:
        mode = item.strip().lower()
        if not mode:
            continue
        if mode == "gps":
            raise DroneRepeaterError(
                "gps cannot be a fallback; GPS must not be the only navigation. "
                "Choose optical-flow, landmark or mesh."
            )
        if mode not in NAV_FALLBACKS:
            raise DroneRepeaterError(
                "navigation fallback must be one of: " + ", ".join(NAV_FALLBACKS)
            )
        if mode not in modes:
            modes.append(mode)
    if not modes:
        raise DroneRepeaterRefused(
            "GPS must not be the only navigation. Add at least one non-GPS "
            "fallback with --nav-fallbacks: optical-flow, landmark or mesh."
        )
    return modes


def _clock_seconds(clock: Any = None) -> float:
    try:
        value = float(clock()) if callable(clock) else None
        if value is not None and math.isfinite(value):
            return value
    except Exception:  # noqa: BLE001 - keep timing usable if a clock fails
        pass
    parsed = parse_iso_stamp(stamp(clock))
    if parsed is not None:
        return parsed
    import time

    return time.time()


def _format_age(seconds: int) -> str:
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    return f"{hours} h {minutes} min ago"


def checkin_freshness(last_heard_at: Any, now_seconds: float) -> Dict[str, Any]:
    """Return last-heard age, display text and stale flag for one node."""
    heard_seconds = parse_iso_stamp(last_heard_at)
    if heard_seconds is None:
        return {
            "last_heard_at": "",
            "last_heard_age_seconds": None,
            "last_heard_display": "unknown",
            "last_heard_stale": True,
            "stale": True,
        }
    age = max(0, int(now_seconds - heard_seconds))
    stale = age > CHECKIN_OVERDUE_SECONDS
    display = _format_age(age)
    if stale:
        display += " - stale, check the node"
    return {
        "last_heard_at": clean(last_heard_at, 40),
        "last_heard_age_seconds": age,
        "last_heard_display": display,
        "last_heard_stale": stale,
        "stale": stale,
    }


def redact_site_label(value: Any) -> str:
    """Hide a site label in summaries while keeping rows distinguishable."""
    text = ""
    try:
        text = clean(value, MAX_NAME)
    except ValueError:
        text = ""
    if not text:
        return ""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:6]
    return f"redacted-site-{digest}"


def _cruise_energy(distance_m: float, wind_mps: float) -> float:
    factor = 1.0 + wind_mps / WIND_ENERGY_DIVISOR
    if wind_mps < 0:
        factor = max(0.5, factor)
    return distance_m * BATTERY_CRUISE_PCT_PER_M * factor


def _cruise_time(distance_m: float, speed_mps: float, wind_mps: float) -> float:
    ground = speed_mps - wind_mps * WIND_SPEED_FACTOR
    ground = max(speed_mps * 0.5, min(speed_mps * 1.5, ground))
    return distance_m / ground


def _vertical_energy(start_m: float, end_m: float) -> float:
    delta = end_m - start_m
    if delta >= 0:
        return delta * BATTERY_CLIMB_PCT_PER_M
    return (-delta) * BATTERY_DESCENT_PCT_PER_M


def _wind_components(
    wind_mps: float,
    direction: str,
    *,
    outbound_wind_mps: Any = "",
    return_wind_mps: Any = "",
) -> Tuple[float, float]:
    """Return signed headwind components for the outbound and return legs.

    A positive value is a headwind (more energy).  A negative value is a
    tailwind (less energy).  ``steady`` keeps the old behaviour: the same wind
    penalty on both legs.
    """
    base = float(wind_mps)
    if direction == "steady":
        outbound = base
        returning = base
    elif direction == "headwind":
        outbound = base
        returning = -base
    elif direction == "tailwind":
        outbound = -base
        returning = base
    else:
        outbound = 0.0
        returning = 0.0
    if outbound_wind_mps not in (None, ""):
        outbound = _number(
            outbound_wind_mps,
            "outbound wind",
            minimum=0.0,
            maximum=MAX_SIM_WIND_MPS,
        )
    if return_wind_mps not in (None, ""):
        returning = _number(
            return_wind_mps,
            "return wind",
            minimum=0.0,
            maximum=MAX_SIM_WIND_MPS,
        )
    return round(outbound, 1), round(returning, 1)


def _mission_energy(
    plan: Mapping[str, Any],
    kind: str,
    outbound_wind_mps: float,
    return_wind_mps: float,
    *,
    hover_s: Optional[float] = None,
) -> float:
    cruise = float(plan["cruise_alt_m"])
    site_alt = float(plan["release_alt_m"])
    distance = float(plan["distance_m"])
    hover = float(plan["hover_s"] if hover_s is None else hover_s)
    total = BATTERY_TAKEOFF_PCT + cruise * BATTERY_CLIMB_PCT_PER_M
    total += _cruise_energy(distance, outbound_wind_mps)
    total += _vertical_energy(cruise, site_alt)
    total += hover * BATTERY_HOVER_PCT_PER_S
    total += BATTERY_RELEASE_PCT if kind == "deploy" else BATTERY_PICKUP_PCT
    total += _vertical_energy(site_alt, cruise)
    total += _cruise_energy(distance, return_wind_mps)
    total += cruise * BATTERY_DESCENT_PCT_PER_M + BATTERY_LAND_PCT
    return total


def _cold_weather(air_temp_c: Optional[float]) -> Dict[str, Any]:
    """Return a labelled conservative cold-battery penalty, not maker data."""
    if air_temp_c is None:
        return {
            "air_temp_c": None,
            "applied": False,
            "battery_penalty_pct": 0.0,
            "note": "No air temperature was entered; no cold-weather battery penalty was applied.",
        }
    temp = float(air_temp_c)
    penalty = max(
        0.0,
        min(
            MAX_COLD_WEATHER_PENALTY_PCT,
            (COLD_WEATHER_THRESHOLD_C - temp) * COLD_WEATHER_PENALTY_PER_C_PCT,
        ),
    )
    applied = penalty > 0.0
    return {
        "air_temp_c": round(temp, 1),
        "applied": applied,
        "battery_penalty_pct": round(penalty, 1),
        "note": (
            "Conservative simulation battery penalty for cold air, not aircraft "
            "maker data. Follow the aircraft and battery maker limits for any real flight."
        ),
        "warning": (
            f"cold air {temp:g} C: a conservative {round(penalty, 1):.1f}% battery "
            "penalty was applied for this simulation only; follow the aircraft "
            "and battery maker limits for any real flight"
        )
        if applied
        else "",
    }


def _energy_range(
    plan: Mapping[str, Any],
    kind: str,
    *,
    outbound_wind_mps: float,
    return_wind_mps: float,
    battery_pct: float,
    cold_penalty_pct: float,
) -> Dict[str, Any]:
    """Report best, expected and worst mission and return energy values."""
    wind_unc = max(0.0, float(plan.get("wind_uncertainty_mps", 0.0) or 0.0))
    hover_unc = max(0.0, float(plan.get("hover_uncertainty_s", 0.0) or 0.0))
    battery_unc = max(0.0, float(plan.get("battery_uncertainty_pct", 0.0) or 0.0))
    hover_nominal = float(plan["hover_s"])
    reserve = float(plan["reserve_pct"])
    base_battery = max(0.0, float(battery_pct) - float(cold_penalty_pct))

    def scenario(out_delta: float, ret_delta: float, hover: float, battery: float) -> Dict[str, Any]:
        hover_value = max(0.0, hover)
        mission = _mission_energy(
            plan,
            kind,
            outbound_wind_mps + out_delta,
            return_wind_mps + ret_delta,
            hover_s=hover_value,
        )
        start_battery = max(0.0, min(100.0, battery))
        landing = start_battery - mission
        return_energy = _failsafe_return_energy(
            plan,
            return_wind_mps + ret_delta,
            position="site",
            altitude_m=float(plan["release_alt_m"]),
        )
        return {
            "battery_start_pct": round(start_battery, 1),
            "mission_energy_pct": round(mission, 1),
            "return_energy_pct": round(return_energy, 1),
            "landing_battery_pct": round(landing, 1),
        }

    best = scenario(-wind_unc, -wind_unc, hover_nominal - hover_unc, base_battery + battery_unc)
    expected = scenario(0.0, 0.0, hover_nominal, base_battery)
    worst = scenario(
        wind_unc, wind_unc, hover_nominal + hover_unc, base_battery - battery_unc
    )
    worst_below = worst["landing_battery_pct"] < reserve - 1e-9
    return {
        "best": best,
        "expected": expected,
        "worst": worst,
        "reserve_pct": reserve,
        "worst_case_landing_battery_pct": worst["landing_battery_pct"],
        "worst_case_below_reserve": worst_below,
        "uncertainty": {
            "wind_mps": round(wind_unc, 1),
            "hover_s": round(hover_unc, 1),
            "battery_pct": round(battery_unc, 1),
            "cold_battery_penalty_pct": round(float(cold_penalty_pct), 1),
        },
    }


def _choose_fallback(
    plan: Mapping[str, Any],
    *,
    altitude_m: float,
    wind_mps: float,
    range_m: float,
) -> str:
    for mode in plan.get("nav_fallbacks", []):
        if mode == "optical-flow":
            if (
                altitude_m <= OPTICAL_FLOW_MAX_ALT_M + 1e-9
                and wind_mps <= OPTICAL_FLOW_MAX_WIND_MPS + 1e-9
            ):
                return mode
        elif mode == "landmark":
            if int(plan.get("landmarks", 0)) >= 1:
                return mode
        elif mode == "mesh":
            if (
                int(plan.get("mesh_relays", 0)) >= 1
                and range_m <= MESH_NAV_MAX_DISTANCE_M + 1e-9
            ):
                return mode
    return ""


def _failsafe_return_energy(
    plan: Mapping[str, Any],
    return_wind_mps: float,
    *,
    position: str,
    altitude_m: float,
) -> float:
    if position == "home_air":
        return altitude_m * BATTERY_DESCENT_PCT_PER_M + BATTERY_LAND_PCT
    cruise = float(plan["cruise_alt_m"])
    site_alt = float(plan["release_alt_m"])
    return (
        _vertical_energy(site_alt, cruise)
        + _cruise_energy(float(plan["distance_m"]), return_wind_mps)
        + cruise * BATTERY_DESCENT_PCT_PER_M
        + BATTERY_LAND_PCT
    )


def _failsafe_return_time(
    plan: Mapping[str, Any], return_wind_mps: float, position: str
) -> float:
    speed = float(plan["cruise_speed_mps"])
    climb_speed = float(plan["climb_speed_mps"])
    cruise = float(plan["cruise_alt_m"])
    if position == "home_air":
        return cruise / climb_speed
    site_alt = float(plan["release_alt_m"])
    return (
        abs(site_alt - cruise) / climb_speed
        + _cruise_time(float(plan["distance_m"]), speed, return_wind_mps)
        + cruise / climb_speed
    )


def _run_flight(
    plan: Mapping[str, Any],
    kind: str,
    *,
    wind_mps: float,
    gust_mps: float,
    battery_pct: float,
    fault: str,
    fault_phase: str,
    outbound_wind_mps: Optional[float] = None,
    return_wind_mps: Optional[float] = None,
    wind_direction: str = "steady",
    air_temp_c: Optional[float] = None,
    drop_zone: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Run one deterministic deploy or retrieval simulation.

    This is pure arithmetic.  It does not touch state, hardware, radio or
    network.  A fault applies at the start of the chosen phase: ``outbound``
    is after takeoff, ``site`` is after arrival before release or pickup, and
    ``return`` is at the site after release or pickup before the return leg.
    """
    events: List[Dict[str, Any]] = []
    nav_log: List[Dict[str, Any]] = []
    warnings: List[str] = []
    clock = 0.0
    out_wind = float(wind_mps if outbound_wind_mps is None else outbound_wind_mps)
    ret_wind = float(wind_mps if return_wind_mps is None else return_wind_mps)
    wind_for_nav = max(abs(out_wind), abs(ret_wind), abs(float(wind_mps)))
    cold = _cold_weather(air_temp_c)
    if cold.get("applied") and cold.get("warning"):
        warnings.append(str(cold["warning"]))
    effective_battery = max(0.0, float(battery_pct) - float(cold["battery_penalty_pct"]))
    battery = effective_battery
    energy_range = _energy_range(
        plan,
        kind,
        outbound_wind_mps=out_wind,
        return_wind_mps=ret_wind,
        battery_pct=float(battery_pct),
        cold_penalty_pct=float(cold["battery_penalty_pct"]),
    )
    cruise_alt = float(plan["cruise_alt_m"])
    site_alt = float(plan["release_alt_m"])
    distance = float(plan["distance_m"])
    speed = float(plan["cruise_speed_mps"])
    climb_speed = float(plan["climb_speed_mps"])
    hover_s = float(plan["hover_s"])
    reserve = float(plan["reserve_pct"])
    low_threshold = float(plan["low_battery_pct"])
    failsafe_action = str(plan["failsafe"])
    geofence_m = float(plan.get("geofence_m", distance + DEFAULT_GEOFENCE_MARGIN_M))
    geofence_excursion_attempted = False
    geofence_enforced = False
    failsafe_decision: Optional[Dict[str, Any]] = None
    gps_ok = True
    released = False
    picked_up = False
    site_cost = hover_s * BATTERY_HOVER_PCT_PER_S + (
        BATTERY_RELEASE_PCT if kind == "deploy" else BATTERY_PICKUP_PCT
    )

    def add_event(phase: str, name: str, detail: str = "") -> None:
        events.append(
            {"t": round(clock, 1), "phase": phase, "event": name, "detail": detail}
        )

    def nav_for(phase: str, altitude_m: float, range_m: float) -> str:
        if gps_ok:
            mode = "gps"
        else:
            mode = _choose_fallback(
                plan, altitude_m=altitude_m, wind_mps=wind_for_nav, range_m=range_m
            )
        nav_log.append({"phase": phase, "mode": mode or "none", "gps_ok": gps_ok})
        return mode

    estimate = _mission_energy(plan, kind, out_wind, ret_wind)

    def result(
        outcome: str,
        *,
        flight_go: bool,
        landed_at: str,
        drone_home: bool,
        node_status: str = "",
    ) -> Dict[str, Any]:
        if kind == "deploy":
            status = node_status or ("deployed" if released else "not_deployed")
        else:
            returned = bool(
                picked_up and outcome in ("retrieved", "failsafe_returned")
            )
            status = "returned" if returned else "not_returned"
        return {
            "outcome": outcome,
            "flight_go": flight_go,
            "released": released,
            "picked_up": picked_up,
            "battery_start_pct": round(float(battery_pct), 1),
            "effective_battery_start_pct": round(effective_battery, 1),
            "battery_end_pct": round(max(0.0, battery), 1),
            "duration_s": round(clock, 1),
            "estimated_energy_pct": round(estimate, 1),
            "energy_range": energy_range,
            "energy_best_pct": energy_range["best"]["mission_energy_pct"],
            "energy_expected_pct": energy_range["expected"]["mission_energy_pct"],
            "energy_worst_pct": energy_range["worst"]["mission_energy_pct"],
            "worst_case_landing_battery_pct": energy_range["worst_case_landing_battery_pct"],
            "cold_weather": cold,
            "air_temp_c": cold["air_temp_c"],
            "wind_direction": wind_direction,
            "outbound_wind_mps": round(out_wind, 1),
            "return_wind_mps": round(ret_wind, 1),
            "outbound_headwind_mps": round(out_wind, 1),
            "return_headwind_mps": round(ret_wind, 1),
            "events": events,
            "nav_log": nav_log,
            "warnings": warnings,
            "landed_at": landed_at,
            "drone_home": drone_home,
            "gps_ok": gps_ok,
            "node_status": status,
            "failsafe_decision": failsafe_decision,
            "geofence_m": round(geofence_m, 1),
            "site_inside_geofence": distance <= geofence_m + 1e-9,
            "within_geofence": True,
            "geofence_excursion_attempted": geofence_excursion_attempted,
            "geofence_enforced": geofence_enforced,
        }

    def decide(
        reason: str,
        position: str,
        altitude_m: float,
        *,
        forced_land: str = "",
    ) -> Dict[str, Any]:
        """Record one explicit return-to-home or land-in-place decision."""
        nonlocal failsafe_decision
        needed = _failsafe_return_energy(
            plan, ret_wind, position=position, altitude_m=altitude_m
        )
        landing_battery = battery - needed
        if forced_land:
            action = "land_in_place"
            why = forced_land
        elif failsafe_action == "land":
            action = "land_in_place"
            why = "the plan failsafe action is land"
        elif landing_battery >= reserve - 1e-9:
            action = "return_to_home"
            why = (
                "return-to-home lands with "
                f"{round(landing_battery, 1):.1f}% battery, at or above the "
                f"{reserve:.1f}% reserve"
            )
        else:
            action = "land_in_place"
            why = (
                "return-to-home would land with "
                f"{round(landing_battery, 1):.1f}% battery, below the "
                f"{reserve:.1f}% reserve"
            )
        failsafe_decision = {
            "trigger": reason,
            "action": action,
            "why": why,
            "position": position,
            "altitude_m": round(altitude_m, 1),
            "battery_pct": round(max(0.0, battery), 1),
            "reserve_pct": reserve,
            "return_energy_pct": round(needed, 1),
            "return_landing_battery_pct": round(landing_battery, 1),
            "inside_geofence": True,
        }
        return failsafe_decision

    max_measured_wind = max(abs(out_wind), abs(ret_wind), abs(float(wind_mps)))
    if max_measured_wind > float(plan["wind_limit_mps"]) or gust_mps > float(plan["gust_limit_mps"]):
        add_event(
            "preflight",
            "no_go_wind",
            f"sustained wind {max_measured_wind:g} m/s and gust {gust_mps:g} m/s exceed the "
            f"plan limits of {float(plan['wind_limit_mps']):g} m/s and "
            f"{float(plan['gust_limit_mps']):g} m/s; the simulated flight did not take off",
        )
        return result("no_go_wind", flight_go=False, landed_at="launch", drone_home=True)

    if battery <= low_threshold:
        add_event(
            "preflight",
            "no_go_battery",
            f"battery {battery:.1f}% is at or below the low-battery failsafe "
            f"threshold of {low_threshold:.1f}%; the simulated flight did not take off",
        )
        return result("no_go_battery", flight_go=False, landed_at="launch", drone_home=True)

    if battery - estimate <= low_threshold + 1e-9:
        add_event(
            "preflight",
            "no_go_battery",
            f"battery {battery:.1f}% does not cover the estimated {estimate:.1f}% "
            f"mission use and still finish above the {low_threshold:.1f}% low-battery "
            "failsafe threshold; the simulated flight did not take off",
        )
        return result("no_go_battery", flight_go=False, landed_at="launch", drone_home=True)

    if energy_range["worst_case_below_reserve"]:
        worst_landing = float(energy_range["worst_case_landing_battery_pct"])
        warning = (
            f"worst-case return would land with {worst_landing:.1f}% battery, below "
            f"the {reserve:.1f}% reserve; the simulated flight did not take off"
        )
        warnings.append(warning)
        add_event("preflight", "no_go_worst_case", warning)
        return result("no_go_worst_case", flight_go=False, landed_at="launch", drone_home=True)

    def land_now(
        phase: str,
        altitude_m: float,
        position: str,
        outcome: str,
        detail: str,
    ) -> Dict[str, Any]:
        nonlocal clock, battery
        energy = altitude_m * BATTERY_DESCENT_PCT_PER_M + BATTERY_LAND_PCT
        battery -= energy
        if battery < 0:
            battery = 0.0
            warnings.append("the simulation battery reached 0% during auto-land")
        clock += altitude_m / climb_speed
        add_event(phase, outcome, detail)
        landed_at = "launch" if position == "home_air" else "site"
        if outcome == "failsafe_landed" and released:
            warnings.append(
                "the simulated node remains in the field; the simulated drone landed away from launch"
            )
        if outcome == "failsafe_landed" and kind == "retrieval" and picked_up:
            warnings.append(
                "the simulated node is with the landed drone away from launch, so it is not counted as retrieved"
            )
        return result(
            outcome,
            flight_go=True,
            landed_at=landed_at,
            drone_home=position == "home_air",
        )

    def failsafe(
        reason: str,
        phase: str,
        position: str,
        altitude_m: float,
    ) -> Dict[str, Any]:
        nonlocal clock, battery
        decision = decide(reason, position, altitude_m)
        if decision["action"] == "land_in_place":
            if failsafe_action == "land":
                detail = (
                    f"{reason}; the plan failsafe action is auto-land at the "
                    "current position"
                )
            else:
                detail = (
                    f"{reason}; auto-return would leave "
                    f"{float(decision['return_landing_battery_pct']):.1f}% battery, "
                    f"below the {reserve:.1f}% reserve, so the simulation auto-lands "
                    "at the current position"
                )
            add_event("failsafe", "failsafe_land", detail)
            return land_now("land", altitude_m, position, "failsafe_landed", "auto-land finished")
        needed = _failsafe_return_energy(
            plan, ret_wind, position=position, altitude_m=altitude_m
        )
        clock += _failsafe_return_time(plan, ret_wind, position)
        battery -= needed
        nav_log.append(
            {
                "phase": "failsafe_return",
                "mode": "gps" if gps_ok else "none",
                "gps_ok": gps_ok,
            }
        )
        add_event(
            "failsafe",
            "failsafe_return",
            f"{reason}; auto-return to launch, landing battery "
            f"{round(max(0.0, battery), 1):.1f}% with a {reserve:.1f}% reserve",
        )
        add_event("land", "landed_home", "simulated landing at launch")
        return result(
            "failsafe_returned", flight_go=True, landed_at="launch", drone_home=True
        )

    def geofence_stop(phase: str, position: str, altitude_m: float) -> Dict[str, Any]:
        nonlocal geofence_excursion_attempted, geofence_enforced
        geofence_excursion_attempted = True
        geofence_enforced = True
        add_event(
            phase,
            "geofence_breach",
            f"simulated drift or command would cross the {geofence_m:g} m geofence "
            "around launch; the geofence holds the simulated drone inside the "
            "boundary and starts the failsafe. The simulated drone never crosses "
            "the fence.",
        )
        return failsafe("geofence boundary reached", phase, position, altitude_m)

    def fault_at(
        phase: str, position: str, altitude_m: float
    ) -> Optional[Dict[str, Any]]:
        nonlocal clock, battery, gps_ok
        if fault == "none" or fault_phase != phase:
            return None
        if fault == "geofence":
            return geofence_stop(phase, position, altitude_m)
        if fault == "gps-loss":
            if not gps_ok:
                return None
            gps_ok = False
            add_event(
                phase,
                "gps_lost",
                "simulated GPS loss; fallback navigation will be used",
            )
            return None
        if fault == "link-loss":
            add_event(
                phase,
                "link_lost",
                f"simulated control link loss; failsafe timeout "
                f"{float(plan['link_loss_timeout_s']):g} s",
            )
            clock += float(plan["link_loss_timeout_s"])
            battery -= float(plan["link_loss_timeout_s"]) * BATTERY_HOVER_PCT_PER_S
            add_event(phase, "link_timeout", "failsafe timeout elapsed; the link is still lost")
            return failsafe("control link lost", phase, position, altitude_m)
        if fault == "low-battery":
            battery = min(battery, low_threshold)
            add_event(
                phase,
                "low_battery",
                f"simulated battery sag to {battery:.1f}%, at the low-battery "
                f"failsafe threshold of {low_threshold:.1f}%",
            )
            return failsafe("low battery", phase, position, altitude_m)
        if fault == "gust":
            add_event(
                phase,
                "gust_limit",
                f"simulated gust above the {float(plan['gust_limit_mps']):g} m/s limit",
            )
            return failsafe("gust above limit", phase, position, altitude_m)
        return None

    def no_nav(
        phase: str, altitude_m: float, position: str
    ) -> Dict[str, Any]:
        decide(
            "GPS lost without a working fallback",
            position,
            altitude_m,
            forced_land=(
                "no planned fallback navigation mode is available at this "
                "altitude, wind, landmark or mesh condition"
            ),
        )
        add_event(
            phase,
            "no_fallback_navigation",
            "GPS is lost and no planned fallback navigation mode is available at "
            "this altitude, wind, landmark or mesh condition; the simulation "
            "holds briefly and auto-lands at the current position",
        )
        return land_now(
            "land",
            altitude_m,
            position,
            "failsafe_landed",
            "auto-land after GPS loss without a working fallback",
        )

    # Takeoff and climb at launch.
    battery -= BATTERY_TAKEOFF_PCT + cruise_alt * BATTERY_CLIMB_PCT_PER_M
    clock += cruise_alt / climb_speed
    add_event("takeoff", "took_off", f"simulated climb to {cruise_alt:g} m")
    aborted = fault_at("outbound", "home_air", cruise_alt)
    if aborted is not None:
        return aborted
    if distance > geofence_m + 1e-9:
        geofence_excursion_attempted = True
        geofence_enforced = True
        add_event(
            "outbound",
            "geofence_breach",
            f"the {distance:g} m site is outside the {geofence_m:g} m geofence "
            "around launch; the simulated flight stays inside the fence and "
            "starts the failsafe. The simulated drone never crosses the boundary.",
        )
        return failsafe("site outside geofence", "outbound", "home_air", cruise_alt)

    # Outbound cruise to the site.
    mode = nav_for("outbound", cruise_alt, distance)
    if not mode:
        return no_nav("outbound", cruise_alt, "home_air")
    battery -= _cruise_energy(distance, out_wind)
    clock += _cruise_time(distance, speed, out_wind)
    add_event("outbound", "outbound_cruise", f"{distance:g} m at {speed:g} m/s using {mode}")

    # Descend to the release or pickup height over the tree or mast.
    battery -= _vertical_energy(cruise_alt, site_alt)
    clock += abs(cruise_alt - site_alt) / climb_speed
    add_event(
        "site",
        "at_site",
        f"at {site_alt:g} m over the {plan['structure']} top, {float(plan['mount_height_m']):g} m "
        "mount height",
    )
    aborted = fault_at("site", "site", site_alt)
    if aborted is not None:
        return aborted

    mode = nav_for("site", site_alt, distance)
    if not mode:
        return no_nav("site", site_alt, "site")
    battery -= site_cost
    clock += hover_s
    if kind == "deploy":
        released = True
        add_event(
            "release",
            "released",
            f"simulated release of the {plan['radio']} node at the {plan['structure']} top "
            f"using {mode} for station keeping",
        )
        if drop_zone is None:
            warnings.append(
                "no drop zone and ground clearance record was found for this site; "
                "record one with drop-zone before any real release"
            )
    else:
        picked_up = True
        add_event(
            "pickup",
            "picked_up",
            f"simulated pickup of the {plan['radio']} node using {mode} for station keeping",
        )

    aborted = fault_at("return", "site", site_alt)
    if aborted is not None:
        return aborted

    # Return leg to launch.
    mode = nav_for("return", cruise_alt, distance)
    if not mode:
        return no_nav("return", site_alt, "site")
    battery -= _vertical_energy(site_alt, cruise_alt)
    clock += abs(site_alt - cruise_alt) / climb_speed
    add_event("return", "climb_out", f"climbed to {cruise_alt:g} m for the return leg")
    battery -= _cruise_energy(distance, ret_wind)
    clock += _cruise_time(distance, speed, ret_wind)
    add_event("return", "return_cruise", f"{distance:g} m back to launch using {mode}")

    # Land at launch.
    battery -= cruise_alt * BATTERY_DESCENT_PCT_PER_M + BATTERY_LAND_PCT
    clock += cruise_alt / climb_speed
    outcome = "deployed" if kind == "deploy" else "retrieved"
    add_event("land", "landed", "simulated landing at launch")
    return result(
        outcome,
        flight_go=True,
        landed_at="launch",
        drone_home=True,
        node_status="deployed" if kind == "deploy" else "retrieved",
    )


class DroneRepeaterSimulator:
    """Local plan, simulation run and simulated node check-in store."""

    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return stamp(self.clock)

    def _default(self) -> Dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "plans": [],
            "runs": [],
            "checkins": [],
            "markers": [],
            "launch_gate": {"deploy": None, "retrieve": None},
            "weather": None,
            "surveys": [],
            "drop_zones": [],
        }

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=DroneRepeaterError,
            make_default=self._default,
        )
        gate_raw = state.get("launch_gate", {"deploy": None, "retrieve": None})
        if not isinstance(gate_raw, Mapping):
            raise DroneRepeaterError(
                "the saved state file has a malformed launch_gate object. OffGrid "
                "left it unchanged. Inspect or move it before trying again."
            )
        gate: Dict[str, Optional[Dict[str, Any]]] = {}
        for kind in LAUNCH_CONFIRM_KINDS:
            entry = gate_raw.get(kind)
            if entry is None:
                gate[kind] = None
            elif isinstance(entry, Mapping):
                gate[kind] = dict(entry)
            else:
                raise DroneRepeaterError(
                    "the saved state file has a malformed launch_gate object. "
                    "OffGrid left it unchanged. Inspect or move it before trying "
                    "again."
                )
        markers = rows(state, "markers") if "markers" in state else []
        weather_raw = state.get("weather")
        if weather_raw is None:
            weather = None
        elif isinstance(weather_raw, Mapping):
            weather = dict(weather_raw)
        else:
            raise DroneRepeaterError(
                "the saved state file has a malformed weather object. OffGrid left "
                "it unchanged. Inspect or move it before trying again."
            )
        surveys = rows(state, "surveys") if "surveys" in state else []
        drop_zones = rows(state, "drop_zones") if "drop_zones" in state else []
        return {
            "version": SCHEMA_VERSION,
            "plans": rows(state, "plans"),
            "runs": rows(state, "runs"),
            "checkins": rows(state, "checkins"),
            "markers": markers,
            "launch_gate": gate,
            "weather": weather,
            "surveys": surveys,
            "drop_zones": drop_zones,
        }

    def _save(self, state: Mapping[str, Any]) -> None:
        save_state(
            self.root, STATE_FILENAME, dict(state), error_cls=DroneRepeaterError
        )

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        log_event(
            self.root, category, "drone-repeater", title, detail, at=self._now(), **meta
        )

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    def safety(self) -> Dict[str, Any]:
        return dict(SAFETY)

    @staticmethod
    def _current_plan(state: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        for row in reversed(state["plans"]):
            if row.get("active") is True:
                return row
        return None

    def _require_plan(self, state: Mapping[str, Any]) -> Dict[str, Any]:
        plan = self._current_plan(state)
        if plan is None:
            raise DroneRepeaterRefused(
                "no active drone repeater plan is saved. Run plan-set first."
            )
        return plan

    @staticmethod
    def _with_flags(row: Mapping[str, Any], *, hidden: bool = False) -> Dict[str, Any]:
        item = dict(row)
        item["content_hidden"] = hidden
        item["simulation_only"] = True
        item["gps_only_navigation"] = False
        return item

    @staticmethod
    def _redact_run_row(row: Mapping[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        item["site_label"] = redact_site_label(item.get("site_label"))
        item["site_label_redacted"] = True
        plan = item.get("plan")
        if isinstance(plan, Mapping):
            plan_copy = dict(plan)
            plan_copy["site_label"] = redact_site_label(plan_copy.get("site_label"))
            plan_copy["site_label_redacted"] = True
            item["plan"] = plan_copy
        return item

    @staticmethod
    def _gate_current(
        entry: Any, state: Mapping[str, Any], now_seconds: float
    ) -> bool:
        if not isinstance(entry, Mapping) or entry.get("human_confirmed") is not True:
            return False
        confirmed_seconds = parse_iso_stamp(entry.get("confirmed_at"))
        if confirmed_seconds is None:
            return False
        if now_seconds - confirmed_seconds > LAUNCH_CONFIRM_TTL_SECONDS + 1e-6:
            return False
        weather = state.get("weather")
        current_weather_id = (
            str(weather.get("id") or "") if isinstance(weather, Mapping) else ""
        )
        return str(entry.get("weather_id") or "") == current_weather_id

    def _take_launch_confirmation(
        self,
        state: Dict[str, Any],
        kind: str,
        *,
        plan_id: str = "",
        target_run_id: str = "",
    ) -> Dict[str, Any]:
        gate = state["launch_gate"]
        entry = gate.get(kind)
        if not isinstance(entry, Mapping) or entry.get("human_confirmed") is not True:
            raise DroneRepeaterRefused(
                "a human launch confirmation is required before a simulated "
                "flight can launch or move. After a person checks the plan, "
                "wind, airspace, people and payload, run: offgrid drone-repeater "
                f"launch-confirm --for {kind} with all named preflight checks. "
                "Nothing was changed and no simulated flight took off."
            )
        now_seconds = _clock_seconds(self.clock)
        confirmed_seconds = parse_iso_stamp(entry.get("confirmed_at"))
        if (
            confirmed_seconds is None
            or now_seconds - confirmed_seconds > LAUNCH_CONFIRM_TTL_SECONDS + 1e-6
        ):
            gate[kind] = None
            self._save(state)
            raise DroneRepeaterRefused(
                "the human launch confirmation expired or is stale. A "
                f"confirmation lasts {LAUNCH_CONFIRM_TTL_SECONDS // 60} minutes. "
                "Run launch-confirm again after checking the current conditions; "
                "the stale confirmation was cleared and nothing else changed."
            )
        weather = state.get("weather")
        current_weather_id = (
            str(weather.get("id") or "") if isinstance(weather, Mapping) else ""
        )
        if str(entry.get("weather_id") or "") != current_weather_id:
            gate[kind] = None
            self._save(state)
            raise DroneRepeaterRefused(
                "new weather or wind data was recorded after this launch "
                "confirmation. Run launch-confirm again after checking the new "
                "weather; the old confirmation was cleared and nothing else changed."
            )
        if plan_id and entry.get("plan_id") != plan_id:
            if kind == "retrieve":
                raise DroneRepeaterRefused(
                    "the recorded launch confirmation is for a different "
                    "retrieval plan. Run launch-confirm --for retrieve --run "
                    "<deploy-run-id> after checking the plan; nothing was changed."
                )
            raise DroneRepeaterRefused(
                "the recorded launch confirmation is for a different plan. Run "
                "launch-confirm again for the active plan; nothing was changed."
            )
        if (
            kind == "retrieve"
            and target_run_id
            and entry.get("target_run_id")
            and entry.get("target_run_id") != target_run_id
        ):
            raise DroneRepeaterRefused(
                "the recorded launch confirmation is for a different retrieval "
                "run. Run launch-confirm --for retrieve --run <deploy-run-id> "
                "after checking the plan; nothing was changed."
            )
        confirmation = dict(entry)
        gate[kind] = None
        return confirmation

    def _create_marker(
        self,
        state: Dict[str, Any],
        *,
        run_id: str,
        deploy_run_id: str,
        kind: str,
        site_label: str,
        radio: str,
        landed_at: str,
        node_status: str,
    ) -> Dict[str, Any]:
        if len(state["markers"]) >= MAX_MARKERS:
            raise DroneRepeaterRefused(
                "retrieval marker history is full; no markers or runs were saved"
            )
        marker = {
            "id": new_id("marker", [item.get("id") for item in state["markers"]]),
            "kind": kind,
            "status": "open",
            "run_id": run_id,
            "deploy_run_id": deploy_run_id,
            "site_label": site_label,
            "radio": radio,
            "landed_at": landed_at,
            "node_status": node_status,
            "simulated": True,
            "real_drone_flown": False,
            "created_at": self._now(),
            "resolved_at": "",
        }
        state["markers"].append(marker)
        return marker

    @staticmethod
    def _mark_run_with_marker(run: Dict[str, Any], marker: Mapping[str, Any]) -> None:
        run["events"].append(
            {
                "t": run.get("duration_s", 0.0),
                "phase": "land",
                "event": "retrieval_marker",
                "detail": (
                    f"retrieval marker {marker.get('id')} saved for the "
                    f"simulated {marker.get('kind')} that landed away from "
                    "launch; a person must check and recover it. No real "
                    "drone moved."
                ),
            }
        )
        run["warnings"].append(
            f"retrieval marker {marker.get('id')} was saved because the "
            "simulated drone landed away from launch; run markers to view it, "
            f"and marker-resolve --marker {marker.get('id')} --confirmed yes "
            "after a person recovers it"
        )

    # -- measured weather ------------------------------------------------
    def weather_set(
        self,
        *,
        wind_mps: Any = "",
        gust_mps: Any = "",
        air_temp_c: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        if wind_mps in (None, ""):
            raise DroneRepeaterError("wind is required; pass the measured wind with --wind-mps")
        wind = round(
            _number(wind_mps, "wind", minimum=0.0, maximum=MAX_SIM_WIND_MPS), 1
        )
        if gust_mps in (None, ""):
            gust = round(wind + DEFAULT_SIM_GUST_MARGIN_MPS, 1)
        else:
            gust = round(
                _number(gust_mps, "gust", minimum=0.0, maximum=MAX_SIM_GUST_MPS), 1
            )
        if gust < wind:
            raise DroneRepeaterError(
                f"gust {gust:g} m/s must be at least the sustained wind {wind:g} m/s"
            )
        air_temp: Optional[float] = None
        if air_temp_c not in (None, ""):
            air_temp = round(
                _number(air_temp_c, "air temperature", minimum=-60.0, maximum=60.0), 1
            )
        clean_note = reject_contact_text(note, "note", DroneRepeaterError, limit=MAX_NOTE)
        state = self._load()
        old = state.get("weather") if isinstance(state.get("weather"), Mapping) else None
        existing = [old.get("id")] if old else []
        existing += [
            entry.get("id")
            for entry in state["launch_gate"].values()
            if isinstance(entry, Mapping) and entry.get("id")
        ]
        record = {
            "id": new_id("wx", [item for item in existing if item]),
            "wind_mps": wind,
            "gust_mps": gust,
            "air_temp_c": air_temp,
            "note": clean_note,
            "recorded_at": self._now(),
            "measured_by_owner": True,
        }
        state["weather"] = record
        self._save(state)
        self._log("observation", "Measured weather recorded for drone repeater", f"wind={wind:g} gust={gust:g}")
        cold = _cold_weather(air_temp)
        return {
            "ok": True,
            "weather": dict(record),
            "message": (
                "Measured weather recorded. Any earlier launch confirmation now "
                "needs a new launch-confirm before a simulated flight can use it."
            ),
            "warnings": [cold["warning"]] if cold.get("applied") else [],
            "simulation_only": True,
            "real_drone_flown": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    # -- drop zone and ground clearance ----------------------------------
    def drop_zone_set(
        self,
        *,
        site_label: Any = "",
        canopy_height_m: Any = "",
        clear_radius_m: Any = "",
        people_below: Any = "",
        animals_below: Any = "",
        power_lines: Any = "",
        roads: Any = "",
        water: Any = "",
        landowner_permission: Any = "",
    ) -> Dict[str, Any]:
        canopy = round(
            _number(
                canopy_height_m,
                "canopy height",
                minimum=0.0,
                maximum=120.0,
            ),
            1,
        )
        radius = round(
            _number(
                clear_radius_m,
                "clear drop radius",
                minimum=0.0,
                maximum=300.0,
            ),
            1,
        )
        people = _flag(people_below, "people below")
        animals = _flag(animals_below, "animals below")
        lines = _flag(power_lines, "power lines")
        road = _flag(roads, "roads")
        wet = _flag(water, "water")
        permission = _flag(landowner_permission, "landowner permission")
        reasons: List[str] = []
        if people:
            reasons.append("people are below")
        if animals:
            reasons.append("animals are below")
        if lines:
            reasons.append("power lines are present")
        if road:
            reasons.append("a road is present")
        if wet:
            reasons.append("water is present")
        if not permission:
            reasons.append("landowner permission is not confirmed")
        if radius < MIN_CLEAR_DROP_RADIUS_M - 1e-9:
            reasons.append(
                f"clear drop radius {radius:g} m is smaller than {MIN_CLEAR_DROP_RADIUS_M:g} m"
            )
        clear = not reasons
        state = self._load()
        plan = self._current_plan(state)
        explicit_site = reject_contact_text(
            site_label, "site label", DroneRepeaterError, limit=MAX_NAME
        ) if site_label not in (None, "") else ""
        if explicit_site:
            site = explicit_site
        elif plan is not None:
            site = str(plan.get("site_label") or "")
        else:
            raise DroneRepeaterRefused(
                "no active drone repeater plan is saved and no site label was "
                "given. Run plan-set first or pass the site label."
            )
        if len(state["drop_zones"]) >= MAX_DROP_ZONES:
            raise DroneRepeaterRefused(
                "drop zone record history is full; no drop zone records were deleted"
            )
        record = {
            "id": new_id(
                "dz", [item.get("id") for item in state["drop_zones"]]
            ),
            "plan_id": str(plan.get("id") or "") if plan else "",
            "site_label": site,
            "canopy_height_m": canopy,
            "clear_radius_m": radius,
            "people_below": people,
            "animals_below": animals,
            "power_lines_present": lines,
            "road_present": road,
            "water_present": wet,
            "landowner_permission": permission,
            "clear": clear,
            "not_clear_reasons": reasons,
            "recorded_at": self._now(),
            "simulated_only_release_gate": True,
        }
        state["drop_zones"].append(record)
        self._save(state)
        self._log(
            "decision",
            "Drone drop zone and ground clearance recorded",
            f"clear={clear}",
            drop_zone_id=record["id"],
        )
        warnings = []
        if not clear:
            warnings.append(
                "drop zone is not recorded as clear: " + "; ".join(reasons) + ". A simulated release will be refused until it is recorded clear."
            )
        return {
            "ok": True,
            "drop_zone": dict(record),
            "clear": clear,
            "warnings": warnings,
            "message": (
                "Drop zone and ground clearance recorded as clear."
                if clear
                else "Drop zone recorded, but it is not clear for release."
            ),
            "simulation_only": True,
            "real_drone_flown": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    # -- read-only no-go limits ------------------------------------------
    def limits(self) -> Dict[str, Any]:
        """Show safe wind, battery and hover limits for the saved plan only."""
        state = self._load()
        plan = dict(self._require_plan(state))
        low = float(plan["low_battery_pct"])
        reserve = float(plan["reserve_pct"])
        battery_ref = DEFAULT_SIM_BATTERY_PCT
        wind_ref = DEFAULT_SIM_WIND_MPS
        hover_nominal = float(plan["hover_s"])
        wind_limit = float(plan["wind_limit_mps"])
        gust_limit = float(plan["gust_limit_mps"])

        def landing_battery(battery: float, wind: float, hover: float) -> float:
            energy = _mission_energy(plan, "deploy", wind, wind, hover_s=hover)
            return battery - energy

        def safe_return(battery: float, wind: float, hover: float) -> bool:
            if wind > wind_limit + 1e-9:
                return False
            if wind + DEFAULT_SIM_GUST_MARGIN_MPS > gust_limit + 1e-9:
                return False
            landing = landing_battery(battery, wind, hover)
            return landing >= reserve - 1e-9 and landing > low + 1e-9

        highest_wind = 0.0
        steps = int(round(min(wind_limit, MAX_SIM_WIND_MPS) * 10))
        for index in range(steps + 1):
            candidate = round(index / 10.0, 1)
            if safe_return(battery_ref, candidate, hover_nominal):
                highest_wind = candidate
        lowest_battery: Optional[float] = None
        for index in range(0, 201):
            candidate = round(index / 2.0, 1)
            if candidate <= low:
                continue
            if safe_return(candidate, wind_ref, hover_nominal):
                lowest_battery = candidate
                break
        longest_hover = 0.0
        for index in range(0, int(MAX_HOVER_S) + 1):
            candidate = float(index)
            if safe_return(battery_ref, wind_ref, candidate):
                longest_hover = candidate
        result = {
            "ok": True,
            "read_only": True,
            "writes_state": False,
            "confirmation_required": False,
            "confirmation_used": False,
            "runs_written": False,
            "plan_id": plan.get("id", ""),
            "highest_wind_mps": round(highest_wind, 1),
            "lowest_battery_pct": lowest_battery,
            "longest_hover_s": round(longest_hover, 1),
            "limits": {
                "highest_wind_mps": round(highest_wind, 1),
                "lowest_battery_pct": lowest_battery,
                "longest_hover_s": round(longest_hover, 1),
                "plan_wind_limit_mps": wind_limit,
                "plan_gust_limit_mps": gust_limit,
                "plan_low_battery_pct": low,
                "plan_reserve_pct": reserve,
            },
            "basis": (
                "Saved plan only, using simple simulation arithmetic: reference "
                f"battery {battery_ref:g}%, reference wind {wind_ref:g} m/s on both "
                "legs, and a safe return landing above the low-battery threshold "
                f"({low:g}%) and at or above the {reserve:g}% reserve."
            ),
            "message": (
                "Read-only no-go limits for the saved plan. No run was written, "
                "no launch confirmation was used and no drone was flown."
            ),
            "simulation_only": True,
            "real_drone_flown": False,
            "limits_note": LIMITS,
        }
        return result

    # -- site survey ------------------------------------------------------
    def _survey_photo(self, survey_id: str, photo: Any) -> Dict[str, Any]:
        source = Path(str(photo)).expanduser()
        if is_link_like(source):
            raise DroneRepeaterError(
                "the survey photo must be a real file, not a symbolic link"
            )
        if not source.exists() or not source.is_file():
            raise DroneRepeaterError(f"the survey photo was not found: {source}")
        suffix = source.suffix.lower()
        if suffix not in PHOTO_EXTENSIONS:
            raise DroneRepeaterError(
                "the survey photo must be one of these types: "
                + ", ".join(PHOTO_EXTENSIONS)
            )
        try:
            size = source.stat().st_size
        except OSError as exc:
            raise DroneRepeaterError(f"the survey photo could not be read: {exc}") from None
        if size <= 0:
            raise DroneRepeaterError("the survey photo is empty")
        if size > MAX_PHOTO_BYTES:
            raise DroneRepeaterError(
                f"the survey photo is larger than {MAX_PHOTO_BYTES // (1024 * 1024)} MB"
            )
        try:
            data = source.read_bytes()
        except OSError as exc:
            raise DroneRepeaterError(f"the survey photo could not be read: {exc}") from None
        digest = hashlib.sha256(data).hexdigest()
        folder = self.root / ".offgrid" / "field" / PHOTO_SUBDIRECTORY
        for guard in (
            self.root / ".offgrid",
            self.root / ".offgrid" / "field",
            self.root / ".offgrid" / "field" / "drone-repeater",
            folder,
        ):
            if is_link_like(guard):
                raise DroneRepeaterError("the survey photo folder must not be a symbolic link")
            if guard.exists() and not guard.is_dir():
                raise DroneRepeaterError("the survey photo path is not a folder")
        try:
            ensure_private_dir(folder)
        except OSError as exc:
            raise DroneRepeaterError(
                f"the survey photo folder could not be made: {exc}"
            ) from None
        destination = folder / f"{survey_id}-{digest[:12]}{suffix}"
        if is_link_like(destination):
            raise DroneRepeaterError("the survey photo file must not be a symbolic link")
        if not destination.exists():
            try:
                temporary = destination.with_name(destination.name + ".tmp")
                if is_link_like(temporary):
                    raise DroneRepeaterError(
                        "the survey photo file must not be a symbolic link"
                    )
                temporary.write_bytes(data)
                temporary.replace(destination)
                harden_file(destination)
            except DroneRepeaterError:
                raise
            except OSError as exc:
                raise DroneRepeaterError(
                    f"the survey photo could not be saved: {exc}"
                ) from None
        relative = destination.relative_to(self.root).as_posix()
        return {
            "name": clean(source.name, 160),
            "path": relative,
            "sha256": digest,
            "bytes": len(data),
            "analyzed_by_offgrid": False,
        }

    def site_survey(
        self,
        site_label: Any,
        *,
        structure_health: Any = "",
        access: Any = "",
        owner_permission: Any = "",
        hazards: Any = "",
        photos: Any = None,
    ) -> Dict[str, Any]:
        site = reject_contact_text(
            site_label, "site label", DroneRepeaterError, limit=MAX_NAME
        )
        if not site:
            raise DroneRepeaterError("site label is required")
        health = _choice(structure_health, "structure health", SURVEY_HEALTH)
        clean_access = _text(access, "access", limit=MAX_NOTE)
        clean_hazards = _text(hazards, "nearby hazards", limit=MAX_NOTE)
        permission = _choice(
            owner_permission, "owner permission", ("yes", "no", "unknown")
        )
        state = self._load()
        if len(state["surveys"]) >= MAX_SURVEYS:
            raise DroneRepeaterRefused(
                "site survey history is full; no surveys were deleted"
            )
        survey_id = new_id("survey", [item.get("id") for item in state["surveys"]])
        if photos in (None, ""):
            photo_paths: List[Any] = []
        elif isinstance(photos, (list, tuple)):
            photo_paths = list(photos)
        else:
            photo_paths = [photos]
        clean_photos = [
            self._survey_photo(survey_id, path) for path in photo_paths if str(path).strip()
        ]
        warnings: List[str] = []
        if health == "poor":
            warnings.append(
                "tree or mast health is recorded as poor; choose another structure or get expert help"
            )
        if permission != "yes":
            warnings.append(
                "landowner permission is not confirmed for this site"
            )
        survey = {
            "id": survey_id,
            "site_label": site,
            "structure_health": health,
            "access": clean_access,
            "owner_permission": permission,
            "hazards": clean_hazards,
            "photos": clean_photos,
            "photo_count": len(clean_photos),
            "recorded_at": self._now(),
            "simulated_only": True,
        }
        state["surveys"].append(survey)
        self._save(state)
        self._log(
            "decision",
            "Drone site survey recorded",
            f"photos={len(clean_photos)}",
            survey_id=survey_id,
        )
        return {
            "ok": True,
            "survey": dict(survey),
            "warnings": warnings,
            "message": (
                "Site survey recorded with hashed photo references. OffGrid does "
                "not analyze photos or replace a site visit by a qualified person."
            ),
            "simulation_only": True,
            "real_drone_flown": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    # -- rough mesh range estimate ---------------------------------------
    def mesh_range(
        self,
        *,
        mount_height_m: Any = "",
        antenna_height_m: Any = 0.5,
        tx_power_dbm: Any = 20,
        node_power_mw: Any = "",
        radio_preset: Any = "long-fast",
        terrain_penalty_pct: Any = 20,
    ) -> Dict[str, Any]:
        state = self._load()
        plan = self._current_plan(state)
        if mount_height_m in (None, ""):
            mount = round(
                float(plan.get("mount_height_m")) if plan else DEFAULT_MOUNT_HEIGHT_M, 1
            )
        else:
            mount = round(
                _number(
                    mount_height_m,
                    "mount height",
                    minimum=MIN_MOUNT_HEIGHT_M,
                    maximum=MAX_MOUNT_HEIGHT_M,
                ),
                1,
            )
        antenna_above = round(
            _number(antenna_height_m, "antenna height", minimum=0.0, maximum=50.0), 1
        )
        if node_power_mw not in (None, ""):
            milliwatts = _number(
                node_power_mw, "node power", minimum=0.1, maximum=10000.0
            )
            tx_dbm = round(10.0 * math.log10(milliwatts), 1)
        else:
            tx_dbm = round(
                _number(tx_power_dbm, "node power", minimum=0.0, maximum=30.0), 1
            )
        preset_text = str(radio_preset or "").strip().lower().replace("_", "-")
        if preset_text not in RADIO_PRESETS:
            raise DroneRepeaterError(
                "radio preset must be one of: " + ", ".join(RADIO_PRESETS)
            )
        terrain = round(
            _number(
                terrain_penalty_pct,
                "terrain penalty",
                minimum=0.0,
                maximum=80.0,
            ),
            1,
        )
        base_km = RADIO_PRESETS[preset_text]
        antenna_agl = mount + antenna_above
        height_factor = max(1.0, antenna_agl / 10.0) ** 0.25
        power_factor = 2.0 ** ((tx_dbm - 20.0) / 6.0)
        terrain_factor = max(0.1, 1.0 - terrain / 100.0)
        range_km = base_km * height_factor * power_factor * terrain_factor
        range_m = int(round(range_km * 1000.0))
        warning = (
            "Rough estimate only, not a coverage promise. Real mesh range changes "
            "with antenna gain, cable loss, buildings, trees, weather, interference "
            "and the actual radio settings. Test on site before relying on it."
        )
        return {
            "ok": True,
            "rough_estimate": True,
            "coverage_promise": False,
            "read_only": True,
            "writes_state": False,
            "confirmation_used": False,
            "mount_height_m": mount,
            "antenna_height_m": antenna_above,
            "antenna_agl_m": round(antenna_agl, 1),
            "node_power_dbm": tx_dbm,
            "node_power_mw": round(10.0 ** (tx_dbm / 10.0), 1),
            "radio_preset": preset_text,
            "preset_base_range_km": base_km,
            "terrain_penalty_pct": terrain,
            "range_m": range_m,
            "range_km": round(range_m / 1000.0, 2),
            "estimate_label": "rough estimate only - not a coverage promise",
            "warning": warning,
            "message": warning,
            "limits": LIMITS,
            "simulation_only": True,
            "real_drone_flown": False,
        }

    # -- privacy and retention review ------------------------------------
    def privacy_review(self, *, older_than_days: Any = 90) -> Dict[str, Any]:
        days = _integer(
            older_than_days, "older-than days", minimum=0, maximum=36500
        )
        state = self._load()
        path = state_file(self.root, STATE_FILENAME)
        exists = False
        try:
            exists = path.is_file()
        except OSError:
            exists = False
        mode = mode_of(path) if exists else None
        readable: Optional[bool]
        permission_check = "posix mode bits"
        if not exists:
            readable = False
            permission_check = "no state file yet"
        elif mode is not None:
            readable = bool(mode & 0o077)
        else:
            permission_check = "windows ACL via icacls"
            try:
                result = subprocess.run(
                    ["icacls", str(path)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                )
                text = (result.stdout or "").lower()
                if result.returncode != 0:
                    readable = None
                else:
                    readable = any(
                        token in text
                        for token in (
                            "builtin\\users",
                            "builtin\\administrators",
                            "nt authority\\system",
                            "owner rights",
                            "everyone",
                            "authenticated users",
                            "interactive",
                            "(i)",
                        )
                    )
            except (OSError, subprocess.SubprocessError, ValueError):
                readable = None
                permission_check = "permission check unavailable"
        now_seconds = _clock_seconds(self.clock)
        cutoff = now_seconds - days * 86400.0
        runs = state.get("runs") or []
        old_runs: List[Dict[str, Any]] = []
        for row in runs:
            created = parse_iso_stamp(row.get("created_at"))
            if created is not None and created <= cutoff:
                old_runs.append(row)
        warnings: List[str] = []
        if exists and readable is True:
            warnings.append(
                "the unencrypted state file is readable by other local accounts; "
                "restrict it to the owner with your operating system permissions"
            )
        elif exists and readable is None:
            warnings.append(
                "could not verify whether the unencrypted state file is readable "
                "by other local accounts; check its permissions yourself"
            )
        if old_runs:
            warnings.append(
                f"{len(old_runs)} run(s) are older than {days} day(s); archive or clear "
                "them with archive --mode archive|clear --confirmed yes"
            )
        runs_summary = [
            {
                "id": row.get("id", ""),
                "kind": row.get("kind", ""),
                "outcome": row.get("outcome", ""),
                "created_at": row.get("created_at", ""),
                "site_label": redact_site_label(row.get("site_label", "")),
                "site_label_redacted": True,
            }
            for row in runs[-20:]
        ]
        return {
            "ok": True,
            "read_only": True,
            "writes_state": False,
            "state_file": str(path),
            "state_file_relative": f".offgrid/field/{STATE_FILENAME}",
            "state_file_exists": exists,
            "encrypted": False,
            "permission_mode": oct(mode) if mode is not None else None,
            "permission_check": permission_check,
            "readable_by_other_local_accounts": readable,
            "warnings": warnings,
            "retention": {
                "older_than_days": days,
                "run_count": len(runs),
                "old_run_count": len(old_runs),
                "old_run_ids": [row.get("id", "") for row in old_runs],
                "checkin_count": len(state.get("checkins") or []),
                "plan_count": len(state.get("plans") or []),
                "archive_file": f".offgrid/field/{ARCHIVE_FILENAME}",
                "archive_hint": "archive --mode archive|clear --older-than-days N --confirmed yes",
            },
            "runs_summary": runs_summary,
            "message": (
                "Privacy and retention review finished. The state file is "
                "unencrypted local JSON; summaries redact site labels."
            ),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    def archive_runs(
        self,
        *,
        older_than_days: Any = 90,
        mode: Any = "archive",
        confirmed: Any = "",
    ) -> Dict[str, Any]:
        clean_mode = _choice(mode, "archive mode", ("archive", "clear"))
        days = _integer(
            older_than_days, "older-than days", minimum=0, maximum=36500
        )
        text = _text(confirmed, "confirmation", limit=20, allow_empty=True).lower()
        if text not in ("yes", "y", "true", "1"):
            raise DroneRepeaterRefused(
                "a person must confirm the retention action before old runs are "
                "archived or cleared. Pass --confirmed yes; nothing was changed."
            )
        state = self._load()
        now_seconds = _clock_seconds(self.clock)
        now_text = iso_stamp(now_seconds)
        cutoff = now_seconds - days * 86400.0
        selected = []
        for row in state["runs"]:
            created = parse_iso_stamp(row.get("created_at"))
            if created is not None and created <= cutoff:
                selected.append(row)
        selected_ids = [str(row.get("id") or "") for row in selected]
        archive_file = f".offgrid/field/{ARCHIVE_FILENAME}"
        if clean_mode == "archive" and selected:
            archive_state = load_strict_state(
                self.root,
                ARCHIVE_FILENAME,
                version=1,
                error_cls=DroneRepeaterError,
                make_default=lambda: {"version": 1, "archived": []},
            )
            archived_rows = rows(archive_state, "archived")
            for row in selected:
                archived_rows.append(
                    {
                        "id": row.get("id", ""),
                        "kind": row.get("kind", ""),
                        "outcome": row.get("outcome", ""),
                        "node_status": row.get("node_status", ""),
                        "released": row.get("released"),
                        "created_at": row.get("created_at", ""),
                        "site_label": redact_site_label(row.get("site_label", "")),
                        "site_label_redacted": True,
                        "archived_at": now_text,
                    }
                )
            save_state(
                self.root,
                ARCHIVE_FILENAME,
                {"version": 1, "archived": archived_rows},
                error_cls=DroneRepeaterError,
            )
        if selected:
            state["runs"] = [
                row for row in state["runs"] if str(row.get("id") or "") not in selected_ids
            ]
            state["checkins"] = [
                row
                for row in state["checkins"]
                if str(row.get("run_id") or "") not in selected_ids
            ]
            self._save(state)
        self._log(
            "action",
            "Drone repeater retention action finished",
            f"mode={clean_mode} runs={len(selected)}",
        )
        verb = "archived" if clean_mode == "archive" else "cleared"
        return {
            "ok": True,
            "confirmed": True,
            "mode": clean_mode,
            "older_than_days": days,
            "cutoff": iso_stamp(cutoff),
            "selected_count": len(selected),
            "archived_count": len(selected) if clean_mode == "archive" else 0,
            "cleared_count": len(selected) if clean_mode == "clear" else 0,
            "selected_run_ids": selected_ids,
            "remaining_run_count": len(state["runs"]),
            "remaining_checkin_count": len(state["checkins"]),
            "archive_file": archive_file if clean_mode == "archive" else "",
            "site_labels_redacted_in_archive": True,
            "message": (
                f"{len(selected)} old run(s) {verb}. Open retrieval markers were "
                "not changed. Site labels in summaries are redacted."
            ),
            "simulation_only": True,
            "real_drone_flown": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
        }

    # -- read-only alert items for field-alerts --------------------------
    def alert_items(self) -> List[Dict[str, Any]]:
        """Return open drone alerts with last-heard age. Read-only."""
        state = self._load()
        now_seconds = _clock_seconds(self.clock)
        runs = state.get("runs") or []
        runs_by_id = {str(row.get("id") or ""): row for row in runs}
        markers = state.get("markers") or []
        open_markers = [row for row in markers if row.get("status") == "open"]
        resolved_ids = set()
        for row in markers:
            if row.get("status") == "open":
                continue
            for key in ("run_id", "deploy_run_id"):
                value = str(row.get(key) or "")
                if value:
                    resolved_ids.add(value)
        rows_out: List[Dict[str, Any]] = []
        for marker in open_markers:
            run_id = str(marker.get("run_id") or "")
            ref = runs_by_id.get(run_id) or {}
            last_heard = ref.get("last_checkin_at") or ref.get("created_at") or marker.get("created_at")
            fresh = checkin_freshness(last_heard, now_seconds)
            rows_out.append(
                {
                    "source": "drone-repeater",
                    "level": "warning",
                    "alert_type": "open_retrieval_marker",
                    "message": (
                        "Open retrieval marker for a simulated "
                        f"{marker.get('kind')} that landed away from launch at "
                        f"{redact_site_label(marker.get('site_label'))}."
                    ),
                    "marker_id": marker.get("id", ""),
                    "run_id": run_id,
                    "deploy_run_id": marker.get("deploy_run_id", ""),
                    "site_label": redact_site_label(marker.get("site_label")),
                    "kind": marker.get("kind", ""),
                    "landed_at": marker.get("landed_at", ""),
                    "node_status": marker.get("node_status", ""),
                    **fresh,
                }
            )
        for run in runs:
            if run.get("landed_at") in (None, "", "launch"):
                continue
            if run.get("drone_home") is True:
                continue
            run_id = str(run.get("id") or "")
            if run_id in resolved_ids:
                continue
            last_heard = run.get("last_checkin_at") or run.get("created_at")
            fresh = checkin_freshness(last_heard, now_seconds)
            rows_out.append(
                {
                    "source": "drone-repeater",
                    "level": "warning",
                    "alert_type": "drone_landed_away",
                    "message": (
                        "Simulated drone landed away from launch at "
                        f"{redact_site_label(run.get('site_label'))}; check the "
                        "retrieval marker and recover it on foot."
                    ),
                    "run_id": run_id,
                    "site_label": redact_site_label(run.get("site_label")),
                    "kind": run.get("kind", ""),
                    "landed_at": run.get("landed_at", ""),
                    "node_status": run.get("node_status", ""),
                    **fresh,
                }
            )
        for run in runs:
            if run.get("kind") != "deploy" or run.get("released") is not True:
                continue
            status = str(run.get("node_status") or "")
            if status not in ("deployed", "checked_in", "checkin_missed"):
                continue
            last_heard = run.get("last_checkin_at") or run.get("created_at")
            fresh = checkin_freshness(last_heard, now_seconds)
            if status == "checkin_missed":
                rows_out.append(
                    {
                        "source": "drone-repeater",
                        "level": "warning",
                        "alert_type": "checkin_missed",
                        "message": (
                            "Simulated node check-in was missed at "
                            f"{redact_site_label(run.get('site_label'))}; a missed "
                            "check-in does not prove the node failed."
                        ),
                        "run_id": run.get("id", ""),
                        "site_label": redact_site_label(run.get("site_label")),
                        "node_status": status,
                        "last_checkin_missed_at": run.get("last_checkin_missed_at", ""),
                        **fresh,
                    }
                )
            elif fresh["last_heard_stale"]:
                rows_out.append(
                    {
                        "source": "drone-repeater",
                        "level": "warning",
                        "alert_type": "checkin_overdue",
                        "message": (
                            "Simulated node check-in is overdue at "
                            f"{redact_site_label(run.get('site_label'))}; last "
                            f"heard {fresh['last_heard_display']}."
                        ),
                        "run_id": run.get("id", ""),
                        "site_label": redact_site_label(run.get("site_label")),
                        "node_status": status,
                        **fresh,
                    }
                )
        return rows_out

    # -- plans -----------------------------------------------------------
    def plan_set(
        self,
        site_label: Any,
        *,
        structure: Any = "tree",
        mount_height_m: Any = DEFAULT_MOUNT_HEIGHT_M,
        distance_m: Any = DEFAULT_DISTANCE_M,
        geofence_m: Any = "",
        radio: Any = "meshtastic",
        cruise_alt_m: Any = DEFAULT_CRUISE_ALT_M,
        release_alt_m: Any = "",
        cruise_speed_mps: Any = DEFAULT_CRUISE_SPEED_MPS,
        climb_speed_mps: Any = DEFAULT_CLIMB_SPEED_MPS,
        wind_limit_mps: Any = DEFAULT_WIND_LIMIT_MPS,
        gust_limit_mps: Any = DEFAULT_GUST_LIMIT_MPS,
        reserve_pct: Any = DEFAULT_RESERVE_PCT,
        low_battery_pct: Any = "",
        failsafe: Any = "return",
        link_loss_timeout_s: Any = DEFAULT_LINK_TIMEOUT_S,
        hover_s: Any = DEFAULT_HOVER_S,
        landmarks: Any = DEFAULT_LANDMARKS,
        mesh_relays: Any = DEFAULT_MESH_RELAYS,
        nav_fallbacks: Any = "optical-flow,landmark,mesh",
        wind_uncertainty_mps: Any = 0,
        hover_uncertainty_s: Any = 0,
        battery_uncertainty_pct: Any = 0,
        note: Any = "",
    ) -> Dict[str, Any]:
        site = reject_contact_text(site_label, "site label", DroneRepeaterError, limit=MAX_NAME)
        if not site:
            raise DroneRepeaterError("site label is required")
        clean_structure = _choice(structure, "structure", STRUCTURES)
        clean_radio = _choice(radio, "radio", RADIOS)
        mount = round(
            _number(
                mount_height_m,
                "mount height",
                minimum=MIN_MOUNT_HEIGHT_M,
                maximum=MAX_MOUNT_HEIGHT_M,
            ),
            2,
        )
        distance = round(
            _number(
                distance_m,
                "distance",
                minimum=MIN_DISTANCE_M,
                maximum=MAX_DISTANCE_M,
            ),
            1,
        )
        if geofence_m in (None, ""):
            fence = round(distance + DEFAULT_GEOFENCE_MARGIN_M, 1)
        else:
            fence = round(
                _number(
                    geofence_m,
                    "geofence radius",
                    minimum=1.0,
                    maximum=GEOFENCE_MAX_M,
                ),
                1,
            )
        if fence < distance + GEOFENCE_MIN_MARGIN_M - 1e-9:
            raise DroneRepeaterError(
                f"geofence radius {fence:g} m must be at least "
                f"{distance + GEOFENCE_MIN_MARGIN_M:g} m so the {distance:g} m "
                "site stays inside the geofence"
            )
        cruise = round(
            _number(
                cruise_alt_m,
                "cruise altitude",
                minimum=MIN_CRUISE_ALT_M,
                maximum=MAX_CRUISE_ALT_M,
            ),
            1,
        )
        if release_alt_m in (None, ""):
            release = round(mount + RELEASE_CLEARANCE_DEFAULT_M, 1)
        else:
            release = round(
                _number(
                    release_alt_m,
                    "release altitude",
                    minimum=MIN_RELEASE_ALT_M,
                    maximum=MAX_CRUISE_ALT_M,
                ),
                1,
            )
        if release < mount + MIN_RELEASE_CLEARANCE_M - 1e-9:
            raise DroneRepeaterError(
                f"release altitude {release:g} m must be at least "
                f"{MIN_RELEASE_CLEARANCE_M:g} m above the {mount:g} m {clean_structure} top"
            )
        if release > cruise + 1e-9:
            raise DroneRepeaterError(
                f"release altitude {release:g} m must not be above the cruise "
                f"altitude {cruise:g} m; raise the cruise altitude"
            )
        speed = round(
            _number(
                cruise_speed_mps,
                "cruise speed",
                minimum=MIN_CRUISE_SPEED_MPS,
                maximum=MAX_CRUISE_SPEED_MPS,
            ),
            2,
        )
        climb_speed = round(
            _number(
                climb_speed_mps,
                "climb speed",
                minimum=MIN_CLIMB_SPEED_MPS,
                maximum=MAX_CLIMB_SPEED_MPS,
            ),
            2,
        )
        wind_limit = round(
            _number(
                wind_limit_mps,
                "wind limit",
                minimum=MIN_WIND_LIMIT_MPS,
                maximum=MAX_WIND_LIMIT_MPS,
            ),
            1,
        )
        gust_limit = round(
            _number(
                gust_limit_mps,
                "gust limit",
                minimum=MIN_GUST_LIMIT_MPS,
                maximum=MAX_GUST_LIMIT_MPS,
            ),
            1,
        )
        if gust_limit <= wind_limit:
            raise DroneRepeaterError(
                f"gust limit {gust_limit:g} m/s must be greater than the sustained "
                f"wind limit {wind_limit:g} m/s"
            )
        reserve = round(
            _number(
                reserve_pct,
                "reserve",
                minimum=MIN_RESERVE_PCT,
                maximum=MAX_RESERVE_PCT,
            ),
            1,
        )
        if low_battery_pct in (None, ""):
            low = round(reserve + DEFAULT_LOW_BATTERY_MARGIN_PCT, 1)
        else:
            low = round(
                _number(
                    low_battery_pct,
                    "low-battery threshold",
                    minimum=MIN_LOW_BATTERY_PCT,
                    maximum=MAX_LOW_BATTERY_PCT,
                ),
                1,
            )
        if low <= reserve:
            raise DroneRepeaterError(
                f"low-battery threshold {low:g}% must be above the {reserve:g}% reserve"
            )
        clean_failsafe = _choice(failsafe, "failsafe", FAILSAFES)
        timeout = round(
            _number(
                link_loss_timeout_s,
                "link-loss timeout",
                minimum=MIN_LINK_TIMEOUT_S,
                maximum=MAX_LINK_TIMEOUT_S,
            ),
            1,
        )
        hover = round(
            _number(hover_s, "hover time", minimum=MIN_HOVER_S, maximum=MAX_HOVER_S), 1
        )
        clean_landmarks = _integer(
            landmarks, "landmarks", minimum=0, maximum=MAX_LANDMARKS
        )
        clean_relays = _integer(
            mesh_relays, "mesh relays", minimum=0, maximum=MAX_MESH_RELAYS
        )
        fallbacks = _fallbacks(nav_fallbacks)
        wind_unc = round(
            _number(
                wind_uncertainty_mps,
                "wind uncertainty",
                minimum=0.0,
                maximum=MAX_WIND_UNCERTAINTY_MPS,
            ),
            1,
        )
        hover_unc = round(
            _number(
                hover_uncertainty_s,
                "hover uncertainty",
                minimum=0.0,
                maximum=MAX_HOVER_UNCERTAINTY_S,
            ),
            1,
        )
        battery_unc = round(
            _number(
                battery_uncertainty_pct,
                "battery uncertainty",
                minimum=0.0,
                maximum=MAX_BATTERY_UNCERTAINTY_PCT,
            ),
            1,
        )
        clean_note = reject_contact_text(
            note, "note", DroneRepeaterError, limit=MAX_NOTE
        )

        warnings = self._nav_warnings(
            cruise, fallbacks, distance, clean_landmarks, clean_relays
        )
        state = self._load()
        matching_survey = next(
            (
                row
                for row in reversed(state.get("surveys") or [])
                if row.get("site_label") == site
            ),
            None,
        )
        survey_id = ""
        if matching_survey is None:
            warnings.append(
                "no site survey is recorded for this site; record tree or mast "
                "health, access, owner permission, hazards and hashed photos "
                "with site-survey before flight"
            )
        else:
            survey_id = str(matching_survey.get("id") or "")
        if len(state["plans"]) >= MAX_PLANS:
            raise DroneRepeaterRefused(
                "plan history is full; no plans were deleted"
            )
        for row in state["plans"]:
            if row.get("active") is True:
                row["active"] = False
                row["superseded_at"] = self._now()
        plan = {
            "id": new_id("plan", [item.get("id") for item in state["plans"]]),
            "site_label": site,
            "structure": clean_structure,
            "mount_height_m": mount,
            "distance_m": distance,
            "geofence_m": fence,
            "radio": clean_radio,
            "cruise_alt_m": cruise,
            "release_alt_m": release,
            "cruise_speed_mps": speed,
            "climb_speed_mps": climb_speed,
            "wind_limit_mps": wind_limit,
            "gust_limit_mps": gust_limit,
            "reserve_pct": reserve,
            "low_battery_pct": low,
            "failsafe": clean_failsafe,
            "link_loss_timeout_s": timeout,
            "hover_s": hover,
            "landmarks": clean_landmarks,
            "mesh_relays": clean_relays,
            "nav_fallbacks": fallbacks,
            "wind_uncertainty_mps": wind_unc,
            "hover_uncertainty_s": hover_unc,
            "battery_uncertainty_pct": battery_unc,
            "survey_id": survey_id,
            "gps_primary": True,
            "gps_only_navigation": False,
            "note": clean_note,
            "active": True,
            "superseded_at": "",
            "created_at": self._now(),
        }
        state["launch_gate"] = {"deploy": None, "retrieve": None}
        state["plans"].append(plan)
        self._save(state)
        self._log("decision", "Drone repeater plan saved", "", plan_id=plan["id"])
        return {
            "ok": True,
            "plan": self._with_flags(plan),
            "warnings": warnings,
            "simulation_only": True,
            "real_drone_flown": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    @staticmethod
    def _nav_warnings(
        cruise_alt: float,
        fallbacks: Sequence[str],
        distance: float,
        landmarks: int,
        mesh_relays: int,
    ) -> List[str]:
        warnings: List[str] = []
        high_cover = ("landmark" in fallbacks and landmarks >= 1) or (
            "mesh" in fallbacks and mesh_relays >= 1 and distance <= MESH_NAV_MAX_DISTANCE_M
        )
        if cruise_alt > OPTICAL_FLOW_MAX_ALT_M and not high_cover:
            warnings.append(
                f"optical-flow is only simulated at or below {OPTICAL_FLOW_MAX_ALT_M:g} m "
                f"and mesh only within {MESH_NAV_MAX_DISTANCE_M:g} m; the {cruise_alt:g} m "
                "cruise has no working non-GPS fallback in this plan"
            )
        if (
            "mesh" in fallbacks
            and mesh_relays >= 1
            and distance > MESH_NAV_MAX_DISTANCE_M
            and "landmark" not in fallbacks
            and cruise_alt > OPTICAL_FLOW_MAX_ALT_M
        ):
            warnings.append(
                f"mesh fallback is limited to {MESH_NAV_MAX_DISTANCE_M:g} m in this "
                "simulation; add landmark or optical-flow coverage"
            )
        return warnings

    def list_plans(self, *, include_hidden: bool = False) -> List[Dict[str, Any]]:
        state = self._load()
        out: List[Dict[str, Any]] = []
        for row in state["plans"]:
            if row.get("active") is True:
                out.append(self._with_flags(row))
            elif include_hidden:
                out.append(
                    {
                        "id": row.get("id"),
                        "active": False,
                        "superseded_at": row.get("superseded_at", ""),
                        "content_hidden": True,
                        "simulation_only": True,
                    }
                )
        return out

    # -- simulation ------------------------------------------------------
    def _parsed_flight_inputs(
        self,
        *,
        wind_mps: Any,
        gust_mps: Any,
        battery_pct: Any,
        fault: Any,
        fault_phase: Any,
        wind_direction: Any = "steady",
        outbound_wind_mps: Any = "",
        return_wind_mps: Any = "",
        air_temp_c: Any = "",
    ) -> Tuple[float, float, float, str, str, float, float, str, Optional[float]]:
        if wind_mps in (None, ""):
            wind_value = DEFAULT_SIM_WIND_MPS
        else:
            wind_value = wind_mps
        wind = round(
            _number(wind_value, "wind", minimum=0.0, maximum=MAX_SIM_WIND_MPS), 1
        )
        if gust_mps in (None, ""):
            gust = round(wind + DEFAULT_SIM_GUST_MARGIN_MPS, 1)
        else:
            gust = round(
                _number(gust_mps, "gust", minimum=0.0, maximum=MAX_SIM_GUST_MPS), 1
            )
        if gust < wind:
            raise DroneRepeaterError(
                f"gust {gust:g} m/s must be at least the sustained wind {wind:g} m/s"
            )
        battery = round(
            _number(battery_pct, "battery", minimum=0.0, maximum=100.0), 1
        )
        clean_fault = _choice(fault, "fault", FAULTS)
        clean_phase = _choice(fault_phase, "fault phase", FAULT_PHASES)
        direction = str(wind_direction or "steady").strip().lower()
        if direction not in WIND_DIRECTIONS:
            raise DroneRepeaterError(
                "wind direction must be one of: " + ", ".join(WIND_DIRECTIONS)
            )
        out_wind, ret_wind = _wind_components(
            wind,
            direction,
            outbound_wind_mps=outbound_wind_mps,
            return_wind_mps=return_wind_mps,
        )
        air_temp: Optional[float] = None
        if air_temp_c not in (None, ""):
            air_temp = round(
                _number(air_temp_c, "air temperature", minimum=-60.0, maximum=60.0), 1
            )
        return (
            wind,
            gust,
            battery,
            clean_fault,
            clean_phase,
            out_wind,
            ret_wind,
            direction,
            air_temp,
        )

    def simulate(
        self,
        *,
        wind_mps: Any = "",
        gust_mps: Any = "",
        battery_pct: Any = DEFAULT_SIM_BATTERY_PCT,
        fault: Any = "none",
        fault_phase: Any = "outbound",
        wind_direction: Any = "steady",
        outbound_wind_mps: Any = "",
        return_wind_mps: Any = "",
        air_temp_c: Any = "",
    ) -> Dict[str, Any]:
        state = self._load()
        weather = state.get("weather") if isinstance(state.get("weather"), Mapping) else None
        wind_raw = wind_mps
        gust_raw = gust_mps
        air_raw = air_temp_c
        if wind_raw in (None, "") and weather is not None:
            wind_raw = weather.get("wind_mps", DEFAULT_SIM_WIND_MPS)
            if gust_raw in (None, ""):
                gust_raw = weather.get("gust_mps", "")
        if air_raw in (None, "") and weather is not None and weather.get("air_temp_c") is not None:
            air_raw = weather.get("air_temp_c")
        (
            wind,
            gust,
            battery,
            clean_fault,
            clean_phase,
            out_wind,
            ret_wind,
            direction,
            air_temp,
        ) = self._parsed_flight_inputs(
            wind_mps=wind_raw,
            gust_mps=gust_raw,
            battery_pct=battery_pct,
            fault=fault,
            fault_phase=fault_phase,
            wind_direction=wind_direction,
            outbound_wind_mps=outbound_wind_mps,
            return_wind_mps=return_wind_mps,
            air_temp_c=air_raw,
        )
        plan = dict(self._require_plan(state))
        fallbacks = _fallbacks(plan.get("nav_fallbacks"))
        plan["nav_fallbacks"] = fallbacks
        if len(state["runs"]) >= MAX_RUNS:
            raise DroneRepeaterRefused("run history is full; no runs were deleted")
        matching_zones = [
            row
            for row in state.get("drop_zones") or []
            if row.get("site_label") == plan.get("site_label")
        ]
        drop_zone = matching_zones[-1] if matching_zones else None
        if drop_zone is not None and drop_zone.get("clear") is not True:
            reasons = "; ".join(
                str(reason) for reason in drop_zone.get("not_clear_reasons") or []
            )
            raise DroneRepeaterRefused(
                "the recorded drop zone and ground clearance is not clear"
                + (f": {reasons}" if reasons else "")
                + ". Record a clear drop zone with drop-zone before release; "
                "nothing was changed and no simulated flight took off."
            )
        confirmation = self._take_launch_confirmation(
            state, "deploy", plan_id=str(plan.get("id", ""))
        )
        flight = _run_flight(
            plan,
            "deploy",
            wind_mps=wind,
            gust_mps=gust,
            battery_pct=battery,
            fault=clean_fault,
            fault_phase=clean_phase,
            outbound_wind_mps=out_wind,
            return_wind_mps=ret_wind,
            wind_direction=direction,
            air_temp_c=air_temp,
            drop_zone=drop_zone,
        )
        run_id = new_id("run", [item.get("id") for item in state["runs"]])
        run = {
            "id": run_id,
            "kind": "deploy",
            "plan_id": plan.get("id", ""),
            "site_label": plan.get("site_label", ""),
            "radio": plan.get("radio", ""),
            "structure": plan.get("structure", ""),
            "wind_mps": wind,
            "gust_mps": gust,
            "wind_direction": direction,
            "outbound_wind_mps": out_wind,
            "return_wind_mps": ret_wind,
            "weather_id": str(weather.get("id") or "") if weather else "",
            "drop_zone_id": str(drop_zone.get("id") or "") if drop_zone else "",
            "preflight_checks": dict(confirmation.get("checked_items") or {}),
            "battery_start_pct": battery,
            "fault": clean_fault,
            "fault_phase": clean_phase,
            "simulated": True,
            "real_drone_flown": False,
            "real_radio_used": False,
            "launch_confirmation": confirmation,
            "plan": plan,
            **flight,
            "created_at": self._now(),
        }
        marker: Optional[Dict[str, Any]] = None
        if run["landed_at"] != "launch":
            if len(state["markers"]) >= MAX_MARKERS:
                # The attempt used the human confirmation even though it was
                # refused, so the next attempt needs a new confirmation.
                self._save(state)
                raise DroneRepeaterRefused(
                    "retrieval marker history is full; no markers or runs were "
                    "saved. The human launch confirmation was used; run "
                    "launch-confirm again before another attempt."
                )
            marker_kind = "drone" if run.get("released") is True else "drone_and_node"
            marker = self._create_marker(
                state,
                run_id=run_id,
                deploy_run_id=run_id,
                kind=marker_kind,
                site_label=str(run.get("site_label", "")),
                radio=str(run.get("radio", "")),
                landed_at=str(run.get("landed_at", "")),
                node_status=str(run.get("node_status", "")),
            )
            run["marker_id"] = marker["id"]
            run["marker_kind"] = marker_kind
            self._mark_run_with_marker(run, marker)
        state["runs"].append(run)
        self._save(state)
        if run["outcome"] in (
            "no_go_wind",
            "no_go_battery",
            "no_go_worst_case",
            "failsafe_landed",
        ):
            self._log(
                "alert",
                "Drone repeater simulation needs attention",
                f"outcome={run['outcome']}",
                run_id=run["id"],
            )
        else:
            self._log(
                "action",
                "Drone repeater deployment simulated",
                f"outcome={run['outcome']}",
                run_id=run["id"],
            )
        return {
            "ok": True,
            "run": run,
            "outcome": run["outcome"],
            "flight_go": run["flight_go"],
            "released": run["released"],
            "node_status": run["node_status"],
            "launch_confirmation": confirmation,
            "retrieval_marker": marker,
            "geofence_m": run.get("geofence_m"),
            "failsafe_decision": run.get("failsafe_decision"),
            "human_launch_confirmed": True,
            "autonomous_flight": False,
            "autonomous_pursuit": False,
            "simulation_only": True,
            "real_drone_flown": False,
            "gps_only_navigation": False,
            "warnings": run["warnings"],
            "message": self._run_message(run),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    @staticmethod
    def _run_message(run: Mapping[str, Any]) -> str:
        outcome = run.get("outcome")
        if outcome == "deployed":
            return (
                "Simulation finished: the node was released and the simulated drone "
                "returned to launch. No real drone or radio was used."
            )
        if outcome == "retrieved":
            return (
                "Simulation finished: the node was picked up and returned to launch. "
                "No real drone or radio was used."
            )
        if outcome == "no_go_wind":
            return (
                "No-go in simulation: wind or gust is above the plan limit, so the "
                "simulated flight did not take off."
            )
        if outcome == "no_go_battery":
            return (
                "No-go in simulation: battery does not meet the low-battery threshold "
                "and reserve, so the simulated flight did not take off."
            )
        if outcome == "no_go_worst_case":
            return (
                "No-go in simulation: the worst-case return lands below the plan "
                "reserve, so the simulated flight did not take off."
            )
        if outcome == "failsafe_returned":
            return (
                "Failsafe in simulation: the simulated drone returned to launch on its "
                "failsafe or fallback path. Check the released and node status fields."
            )
        if outcome == "failsafe_landed":
            return (
                "Failsafe in simulation: the simulated drone auto-landed at its current "
                "position. Check the events, landed_at and node status fields."
            )
        return "Simulation finished."

    # -- node check-in over the simulated mesh ---------------------------
    def checkin(
        self,
        *,
        heard: Any = "yes",
        hops: Any = 1,
        run_id: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        heard_flag = _flag(heard, "heard")
        hop_count = _integer(hops, "hops", minimum=1, maximum=MAX_HOPS)
        clean_note = reject_contact_text(
            note, "note", DroneRepeaterError, limit=MAX_CHECKIN_NOTE
        )
        ident = _text(run_id, "run id", limit=80, allow_empty=True)
        state = self._load()
        target: Optional[Dict[str, Any]] = None
        if ident:
            target = next(
                (row for row in state["runs"] if row.get("id") == ident), None
            )
            if target is None:
                raise DroneRepeaterError("simulation run not found: " + ident)
            if target.get("kind") != "deploy":
                raise DroneRepeaterRefused(
                    "a check-in applies to a deployment run, not a retrieval run"
                )
            if target.get("released") is not True:
                raise DroneRepeaterRefused(
                    "that simulated deployment did not release a node"
                )
            if target.get("node_status") == "retrieved":
                raise DroneRepeaterRefused(
                    "that simulated node was already retrieved; no check-in is expected"
                )
            if target.get("node_status") == "with_landed_drone":
                raise DroneRepeaterRefused(
                    "that simulated node is with the simulated drone that landed away "
                    "from launch; no mesh check-in is expected"
                )
        else:
            for row in reversed(state["runs"]):
                if (
                    row.get("kind") == "deploy"
                    and row.get("released") is True
                    and row.get("node_status")
                    in ("deployed", "checked_in", "checkin_missed")
                ):
                    target = row
                    break
            if target is None:
                raise DroneRepeaterRefused(
                    "no deployed node is waiting for a simulated check-in. Run "
                    "simulate first, or check the node status."
                )
        if target.get("node_status") not in (
            "deployed",
            "checked_in",
            "checkin_missed",
        ):
            raise DroneRepeaterRefused(
                "that simulated node is not in the field; no check-in is expected"
            )
        if len(state["checkins"]) >= MAX_CHECKINS:
            raise DroneRepeaterRefused(
                "check-in history is full; no check-ins were deleted"
            )
        raw_plan = target.get("plan")
        if not isinstance(raw_plan, Mapping):
            raise DroneRepeaterError(
                "the saved deployment run has a malformed plan snapshot. OffGrid "
                "left it unchanged. Inspect or move the state file before trying again."
            )
        plan = dict(raw_plan)
        radio = str(target.get("radio") or plan.get("radio") or "mesh")
        try:
            relay_number = finite_number(
                plan.get("mesh_relays", 0), "mesh relays", error_cls=ValueError
            )
            if relay_number < 0 or not relay_number.is_integer():
                raise ValueError("mesh relays")
            relays = int(relay_number)
        except (TypeError, ValueError, OverflowError):
            raise DroneRepeaterError(
                "the saved deployment run has a malformed plan snapshot. OffGrid "
                "left it unchanged. Inspect or move the state file before trying again."
            ) from None
        warnings: List[str] = []
        if heard_flag:
            node_status = "checked_in"
            message = (
                f"Simulated check-in heard over the {radio} mesh. This is a local "
                "simulation, not a real radio check."
            )
            if hop_count > 1 and relays < hop_count - 1:
                warnings.append(
                    f"the check-in used {hop_count} hops but the plan has {relays} mesh "
                    "relay(s); treat this simulated check-in as unverified"
                )
        else:
            node_status = "checkin_missed"
            message = (
                "No check-in was heard in this simulation. This does not prove the "
                "node failed. Check the site or plan a retrieval flight."
            )
        row = {
            "id": new_id("checkin", [item.get("id") for item in state["checkins"]]),
            "run_id": target.get("id", ""),
            "radio": radio,
            "heard": heard_flag,
            "hops": hop_count,
            "node_status": node_status,
            "note": clean_note,
            "simulated": True,
            "real_radio_used": False,
            "at": self._now(),
        }
        target["node_status"] = node_status
        if heard_flag:
            target["last_checkin_at"] = row["at"]
        else:
            target["last_checkin_missed_at"] = row["at"]
        state["checkins"].append(row)
        self._save(state)
        self._log(
            "observation",
            "Node check-in simulated",
            f"heard={heard_flag}",
            run_id=target.get("id", ""),
            checkin_id=row["id"],
        )
        return {
            "ok": True,
            "checkin": row,
            "run": target,
            "node_status": node_status,
            "message": message,
            "warnings": warnings,
            "simulated": True,
            "real_radio_used": False,
            "limits": LIMITS,
        }

    # -- retrieval -------------------------------------------------------
    @staticmethod
    def _saved_plan(target: Mapping[str, Any]) -> Dict[str, Any]:
        """Return a validated plan snapshot from a deployment run."""
        raw = target.get("plan")
        if not isinstance(raw, Mapping):
            raise DroneRepeaterError(
                "the saved deployment run has no plan snapshot, so retrieval cannot be simulated"
            )
        plan = dict(raw)
        malformed = (
            "the saved deployment run has a malformed plan snapshot. OffGrid left it "
            "unchanged. Inspect or move the state file before trying again."
        )
        try:
            plan["nav_fallbacks"] = _fallbacks(plan.get("nav_fallbacks"))
            number_keys = (
                "mount_height_m",
                "distance_m",
                "cruise_alt_m",
                "release_alt_m",
                "cruise_speed_mps",
                "climb_speed_mps",
                "wind_limit_mps",
                "gust_limit_mps",
                "reserve_pct",
                "low_battery_pct",
                "link_loss_timeout_s",
                "hover_s",
            )
            for key in number_keys:
                number = finite_number(plan.get(key), key, error_cls=ValueError)
                if number < 0:
                    raise ValueError(key)
                plan[key] = number
            if plan["cruise_speed_mps"] <= 0 or plan["climb_speed_mps"] <= 0:
                raise ValueError("speed")
            if plan.get("failsafe") not in FAILSAFES:
                raise ValueError("failsafe")
            if "geofence_m" not in plan:
                plan["geofence_m"] = plan["distance_m"] + DEFAULT_GEOFENCE_MARGIN_M
            else:
                fence_number = finite_number(
                    plan.get("geofence_m"), "geofence_m", error_cls=ValueError
                )
                if fence_number < 1 or fence_number > GEOFENCE_MAX_M:
                    raise ValueError("geofence_m")
                plan["geofence_m"] = fence_number
            if plan["geofence_m"] < plan["distance_m"] + GEOFENCE_MIN_MARGIN_M - 1e-9:
                raise ValueError("geofence_m")
            for key in ("landmarks", "mesh_relays"):
                number = finite_number(plan.get(key), key, error_cls=ValueError)
                if number < 0 or not number.is_integer():
                    raise ValueError(key)
                plan[key] = int(number)
            for key in (
                "wind_uncertainty_mps",
                "hover_uncertainty_s",
                "battery_uncertainty_pct",
            ):
                if key in plan:
                    number = finite_number(plan.get(key), key, error_cls=ValueError)
                    if number < 0:
                        raise ValueError(key)
                    plan[key] = number
                else:
                    plan[key] = 0.0
        except (DroneRepeaterError, TypeError, ValueError, OverflowError):
            raise DroneRepeaterError(malformed) from None
        return plan

    def retrieve(
        self,
        *,
        run_id: Any = "",
        wind_mps: Any = "",
        gust_mps: Any = "",
        battery_pct: Any = DEFAULT_SIM_BATTERY_PCT,
        fault: Any = "none",
        fault_phase: Any = "outbound",
        wind_direction: Any = "steady",
        outbound_wind_mps: Any = "",
        return_wind_mps: Any = "",
        air_temp_c: Any = "",
    ) -> Dict[str, Any]:
        ident = _text(run_id, "run id", limit=80, allow_empty=True)
        state = self._load()
        weather = state.get("weather") if isinstance(state.get("weather"), Mapping) else None
        wind_raw = wind_mps
        gust_raw = gust_mps
        air_raw = air_temp_c
        if wind_raw in (None, "") and weather is not None:
            wind_raw = weather.get("wind_mps", DEFAULT_SIM_WIND_MPS)
            if gust_raw in (None, ""):
                gust_raw = weather.get("gust_mps", "")
        if air_raw in (None, "") and weather is not None and weather.get("air_temp_c") is not None:
            air_raw = weather.get("air_temp_c")
        (
            wind,
            gust,
            battery,
            clean_fault,
            clean_phase,
            out_wind,
            ret_wind,
            direction,
            air_temp,
        ) = self._parsed_flight_inputs(
            wind_mps=wind_raw,
            gust_mps=gust_raw,
            battery_pct=battery_pct,
            fault=fault,
            fault_phase=fault_phase,
            wind_direction=wind_direction,
            outbound_wind_mps=outbound_wind_mps,
            return_wind_mps=return_wind_mps,
            air_temp_c=air_raw,
        )
        target: Optional[Dict[str, Any]] = None
        if ident:
            target = next(
                (row for row in state["runs"] if row.get("id") == ident), None
            )
            if target is None:
                raise DroneRepeaterError("simulation run not found: " + ident)
            if target.get("kind") != "deploy":
                raise DroneRepeaterRefused(
                    "retrieval needs a deployment run id, not a retrieval run id"
                )
            if target.get("node_status") == "retrieved":
                raise DroneRepeaterRefused(
                    "that simulated node was already retrieved; nothing was changed"
                )
            if target.get("node_status") == "with_landed_drone":
                raise DroneRepeaterRefused(
                    "that simulated node is with the simulated drone that landed away "
                    "from launch; it is not at the site and cannot be retrieved from here"
                )
            if target.get("released") is not True:
                raise DroneRepeaterRefused(
                    "that simulated deployment did not release a node; there is nothing to retrieve"
                )
        else:
            for row in reversed(state["runs"]):
                if (
                    row.get("kind") == "deploy"
                    and row.get("released") is True
                    and row.get("node_status")
                    in ("deployed", "checked_in", "checkin_missed")
                ):
                    target = row
                    break
            if target is None:
                raise DroneRepeaterRefused(
                    "no deployed simulated node is waiting for retrieval. Run "
                    "simulate first, or check the node status."
                )
        if target.get("node_status") not in (
            "deployed",
            "checked_in",
            "checkin_missed",
        ):
            raise DroneRepeaterRefused(
                "that simulated node is not waiting for retrieval; nothing was changed"
            )
        if len(state["runs"]) >= MAX_RUNS:
            raise DroneRepeaterRefused("run history is full; no runs were deleted")
        plan = self._saved_plan(target)
        warnings: List[str] = []
        if target.get("node_status") == "deployed":
            warnings.append(
                "no check-in was recorded before this retrieval; the node was never "
                "confirmed over the simulated mesh"
            )
        elif target.get("node_status") == "checkin_missed":
            warnings.append(
                "the simulated check-in was not heard before this retrieval"
            )
        confirmation = self._take_launch_confirmation(
            state,
            "retrieve",
            plan_id=str(plan.get("id", "")),
            target_run_id=str(target.get("id", "")),
        )
        flight = _run_flight(
            plan,
            "retrieval",
            wind_mps=wind,
            gust_mps=gust,
            battery_pct=battery,
            fault=clean_fault,
            fault_phase=clean_phase,
            outbound_wind_mps=out_wind,
            return_wind_mps=ret_wind,
            wind_direction=direction,
            air_temp_c=air_temp,
            drop_zone=None,
        )
        run_id = new_id("run", [item.get("id") for item in state["runs"]])
        run = {
            "id": run_id,
            "kind": "retrieval",
            "plan_id": plan.get("id", ""),
            "deploy_run_id": target.get("id", ""),
            "site_label": plan.get("site_label", ""),
            "radio": plan.get("radio", ""),
            "structure": plan.get("structure", ""),
            "wind_mps": wind,
            "gust_mps": gust,
            "wind_direction": direction,
            "outbound_wind_mps": out_wind,
            "return_wind_mps": ret_wind,
            "weather_id": str(weather.get("id") or "") if weather else "",
            "preflight_checks": dict(confirmation.get("checked_items") or {}),
            "battery_start_pct": battery,
            "fault": clean_fault,
            "fault_phase": clean_phase,
            "simulated": True,
            "real_drone_flown": False,
            "real_radio_used": False,
            "launch_confirmation": confirmation,
            "plan": plan,
            **flight,
            "created_at": self._now(),
        }
        run["node_returned"] = bool(
            run.get("picked_up")
            and run.get("outcome") in ("retrieved", "failsafe_returned")
        )
        run["warnings"] = warnings + list(run.get("warnings") or [])
        if run.get("landed_at") != "launch" and len(state["markers"]) >= MAX_MARKERS:
            # Save only the consumed launch confirmation; the target node and
            # run history stay unchanged because no run or marker is saved.
            self._save(state)
            raise DroneRepeaterRefused(
                "retrieval marker history is full; no markers or runs were "
                "saved. The human launch confirmation was used; run "
                "launch-confirm again before another attempt."
            )
        if run["node_returned"]:
            target["node_status"] = "retrieved"
            target["retrieved_at"] = self._now()
            target["retrieval_run_id"] = run["id"]
        elif run.get("picked_up") and run.get("outcome") == "failsafe_landed":
            # The node left the site with the drone, but did not come home.  Do
            # not leave it looking like it still waits on the treetop.
            target["node_status"] = "with_landed_drone"
            target["landed_drone_run_id"] = run["id"]
        marker: Optional[Dict[str, Any]] = None
        if run.get("landed_at") != "launch":
            marker_kind = (
                "drone_and_node" if run.get("picked_up") is True else "drone"
            )
            marker = self._create_marker(
                state,
                run_id=run_id,
                deploy_run_id=str(target.get("id", "")),
                kind=marker_kind,
                site_label=str(run.get("site_label", "")),
                radio=str(run.get("radio", "")),
                landed_at=str(run.get("landed_at", "")),
                node_status=str(target.get("node_status", "")),
            )
            run["marker_id"] = marker["id"]
            run["marker_kind"] = marker_kind
            self._mark_run_with_marker(run, marker)
        state["runs"].append(run)
        self._save(state)
        if run["outcome"] in (
            "no_go_wind",
            "no_go_battery",
            "no_go_worst_case",
            "failsafe_landed",
        ):
            self._log(
                "alert",
                "Drone repeater retrieval simulation needs attention",
                f"outcome={run['outcome']}",
                run_id=run["id"],
            )
        else:
            self._log(
                "action",
                "Drone repeater retrieval simulated",
                f"outcome={run['outcome']}",
                run_id=run["id"],
            )
        return {
            "ok": True,
            "run": run,
            "outcome": run["outcome"],
            "flight_go": run["flight_go"],
            "picked_up": run["picked_up"],
            "node_returned": run["node_returned"],
            "node_status": target.get("node_status", ""),
            "launch_confirmation": confirmation,
            "retrieval_marker": marker,
            "geofence_m": run.get("geofence_m"),
            "failsafe_decision": run.get("failsafe_decision"),
            "human_launch_confirmed": True,
            "autonomous_flight": False,
            "autonomous_pursuit": False,
            "simulation_only": True,
            "real_drone_flown": False,
            "warnings": run["warnings"],
            "message": self._run_message(run),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    # -- human launch gate and retrieval markers -------------------------
    def launch_confirm(
        self,
        *,
        flight_kind: Any = "deploy",
        confirmed: Any = "",
        run_id: Any = "",
        checks: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        kind = _choice(flight_kind, "launch confirmation kind", LAUNCH_CONFIRM_KINDS)
        raw_checks = dict(checks or {})
        checked: Dict[str, bool] = {}
        missing: List[str] = []
        for key, dest, label in PREFLIGHT_CHECKS:
            raw = raw_checks.get(key, raw_checks.get(dest, ""))
            if raw in (None, ""):
                checked[key] = False
                missing.append(label)
                continue
            value = _flag(raw, label)
            checked[key] = value
            if not value:
                missing.append(label)
        if missing:
            raise DroneRepeaterRefused(
                "a person must confirm each named preflight check before a "
                "simulated launch: plan and limits, measured wind and gust, "
                "airspace, people and drop zone, payload and mount secure, battery "
                "level, and failsafe set. Missing or not confirmed: "
                + ", ".join(missing)
                + ". Pass each --check-... option with yes after checking it; "
                "nothing was changed."
            )
        state = self._load()
        plan = self._require_plan(state)
        ident = _text(run_id, "run id", limit=80, allow_empty=True)
        target_run_id = ""
        plan_id = str(plan.get("id", ""))
        if kind == "retrieve":
            target: Optional[Dict[str, Any]] = None
            if ident:
                target = next(
                    (row for row in state["runs"] if row.get("id") == ident), None
                )
            else:
                for row in reversed(state["runs"]):
                    if (
                        row.get("kind") == "deploy"
                        and row.get("released") is True
                        and row.get("node_status")
                        in ("deployed", "checked_in", "checkin_missed")
                    ):
                        target = row
                        break
            if target is not None and target.get("kind") == "deploy":
                raw_plan = target.get("plan")
                if isinstance(raw_plan, Mapping) and raw_plan.get("id"):
                    plan_id = str(raw_plan.get("id"))
                elif target.get("plan_id"):
                    plan_id = str(target.get("plan_id"))
                target_run_id = str(target.get("id", ""))
        used: List[Any] = []
        for entry in state["launch_gate"].values():
            if isinstance(entry, Mapping):
                used.append(entry.get("id", ""))
        for row in state["runs"]:
            conf = row.get("launch_confirmation")
            if isinstance(conf, Mapping):
                used.append(conf.get("id", ""))
        now_seconds = _clock_seconds(self.clock)
        now_text = iso_stamp(now_seconds)
        expires_at = iso_stamp(now_seconds + LAUNCH_CONFIRM_TTL_SECONDS)
        weather = state.get("weather") if isinstance(state.get("weather"), Mapping) else None
        entry = {
            "id": new_id("confirm", used),
            "kind": kind,
            "human_confirmed": True,
            "confirmed_at": now_text,
            "expires_at": expires_at,
            "expires_in_seconds": LAUNCH_CONFIRM_TTL_SECONDS,
            "plan_id": plan_id,
            "active_plan_id": plan.get("id", ""),
            "target_run_id": target_run_id,
            "weather_id": str(weather.get("id") or "") if weather else "",
            "weather_snapshot": (
                {
                    "wind_mps": weather.get("wind_mps"),
                    "gust_mps": weather.get("gust_mps"),
                    "air_temp_c": weather.get("air_temp_c"),
                }
                if weather
                else None
            ),
            "checked_items": dict(checked),
            "checked": [key for key, _dest, _label in PREFLIGHT_CHECKS if checked.get(key)],
            "statement": (
                "A person confirmed each named preflight check: plan and limits, "
                "measured wind and gust, airspace, people and drop zone, payload "
                "and mount secure, battery level, and failsafe set, for this "
                "simulated flight launch and movement."
            ),
        }
        state["launch_gate"][kind] = entry
        self._save(state)
        self._log("decision", "Human confirmed simulated drone launch", f"kind={kind}")
        return {
            "ok": True,
            "launch_confirmation": dict(entry),
            "kind": kind,
            "gate": "ready",
            "applies_to": "one simulated flight attempt",
            "expires_at": expires_at,
            "expires_in_seconds": LAUNCH_CONFIRM_TTL_SECONDS,
            "checked_items": dict(checked),
            "message": (
                "Human launch confirmation recorded for one simulated flight "
                f"attempt with all named preflight checks. It expires in "
                f"{LAUNCH_CONFIRM_TTL_SECONDS // 60} minutes or when new weather "
                "or wind data is recorded. No real drone or radio was used."
            ),
            "simulation_only": True,
            "real_drone_flown": False,
            "autonomous_flight": False,
            "autonomous_pursuit": False,
            "limits": LIMITS,
        }

    def list_markers(
        self, *, include_all: bool = False, redact: bool = True
    ) -> List[Dict[str, Any]]:
        state = self._load()
        out: List[Dict[str, Any]] = []
        for row in state["markers"]:
            if row.get("status") == "open" or include_all:
                item = dict(row)
                if redact:
                    item["site_label"] = redact_site_label(item.get("site_label"))
                    item["site_label_redacted"] = True
                out.append(item)
        return out

    def resolve_marker(self, marker_id: Any, *, confirmed: Any = "") -> Dict[str, Any]:
        ident = _text(marker_id, "marker id", limit=80, allow_empty=True)
        if not ident:
            raise DroneRepeaterError("marker id is required")
        state = self._load()
        marker = next((row for row in state["markers"] if row.get("id") == ident), None)
        if marker is None:
            raise DroneRepeaterError("retrieval marker not found: " + ident)
        if marker.get("status") != "open":
            raise DroneRepeaterRefused(
                "that retrieval marker is already resolved; nothing was changed"
            )
        text = _text(confirmed, "confirmation", limit=20, allow_empty=True).lower()
        if text not in ("yes", "y", "true", "1"):
            raise DroneRepeaterRefused(
                "a person must confirm the recovery before a retrieval marker is "
                "resolved. Pass --confirmed yes; nothing was changed."
            )
        marker["status"] = "resolved"
        marker["resolved_at"] = self._now()
        self._save(state)
        self._log("action", "Drone retrieval marker resolved", "", marker_id=ident)
        open_count = sum(1 for row in state["markers"] if row.get("status") == "open")
        return {
            "ok": True,
            "marker": dict(marker),
            "open_marker_count": open_count,
            "message": (
                "Retrieval marker marked resolved after human confirmation. No "
                "real drone moved."
            ),
            "simulation_only": True,
            "real_drone_flown": False,
            "limits": LIMITS,
        }

    # -- Part 107 guidance ----------------------------------------------
    @staticmethod
    def part_107(
        *,
        purpose: Any = "unsure",
        weight_g: Any = "",
        altitude_ft: Any = 400,
        controlled_airspace: Any = "unknown",
        visual_line_of_sight: Any = "unknown",
        over_people: Any = "unknown",
        night: Any = "unknown",
        payload_drop: Any = "yes",
        pilot_certificate: Any = "unknown",
        registered: Any = "unknown",
        trust_test: Any = "unknown",
    ) -> Dict[str, Any]:
        """Return plain Part 107 or recreational guidance.  No state is changed."""
        clean_purpose = _choice(purpose, "purpose", PART_107_PURPOSES)
        weight_raw = "" if weight_g is None else str(weight_g).strip()
        weight: Optional[float] = None
        if weight_raw:
            weight = round(
                _number(
                    weight_g,
                    "all-up weight",
                    minimum=MIN_WEIGHT_G,
                    maximum=MAX_WEIGHT_G,
                ),
                1,
            )
        altitude = round(
            _number(altitude_ft, "altitude", minimum=0.0, maximum=5000.0), 1
        )
        controlled = _choice(controlled_airspace, "controlled airspace", PART_107_ANSWERS)
        vlos = _choice(visual_line_of_sight, "visual line of sight", PART_107_ANSWERS)
        people = _choice(over_people, "over people", PART_107_ANSWERS)
        night_op = _choice(night, "night", PART_107_ANSWERS)
        drop = _choice(payload_drop, "payload drop", PART_107_ANSWERS)
        certificate = _choice(pilot_certificate, "pilot certificate", PART_107_ANSWERS)
        registered_answer = _choice(registered, "registration", PART_107_ANSWERS)
        trust = _choice(trust_test, "TRUST test", PART_107_ANSWERS)

        weight_known = weight is not None
        sub_250g = (weight < PART_107_REGISTRATION_EXEMPTION_G) if weight_known else None
        over_small_uas = (
            weight >= PART_107_SMALL_UAS_LIMIT_G if weight_known else False
        )
        part_107_required = clean_purpose in ("business", "unsure")
        recreational = clean_purpose == "recreational"
        remote_pilot_certificate_required = part_107_required
        trust_required = recreational
        if part_107_required:
            registration_required: Optional[bool] = True
        elif weight_known:
            registration_required = bool(weight >= PART_107_REGISTRATION_EXEMPTION_G)
        else:
            registration_required = None
        if part_107_required or registration_required is True:
            remote_id_required: Optional[bool] = True
        elif registration_required is False:
            remote_id_required = False
        else:
            remote_id_required = None
        if controlled == "yes":
            airspace_authorization_required: Optional[bool] = True
        elif controlled == "no":
            airspace_authorization_required = False
        else:
            airspace_authorization_required = None

        requirements: List[str] = []
        warnings: List[str] = []
        blockers: List[str] = []
        missing: List[str] = []
        waivers: List[str] = []

        if part_107_required:
            requirements.extend(
                [
                    "Remote pilot certificate with a small UAS rating, or direct supervision by a person who holds one.",
                    "Register the drone with the FAA in FAADroneZone and mark the registration number on the outside. Every drone flown under Part 107 must be registered, even one under 250 g.",
                    "Comply with Remote ID.",
                    "Keep the drone within visual line of sight or use a visual observer to help maintain visual line of sight.",
                    "Stay at or below 400 ft above ground level unless within 400 ft of a structure and no higher than 400 ft above its top; a waiver is needed to go higher.",
                    "Do not exceed 100 mph groundspeed, keep at least 3 statute miles flight visibility, and stay at least 500 ft below and 2,000 ft horizontally from clouds.",
                    "Get FAA authorization before flying in Class B, C, D or surface Class E airspace.",
                    "Do not fly over people unless the aircraft meets an operations-over-people category or you hold an FAA waiver.",
                    "Never fly carelessly or recklessly, and do not drop an object in a way that creates an undue hazard to persons or property (14 CFR 107.23).",
                    "Do not carry hazardous material without an FAA exemption; check the battery and node materials before any real flight.",
                    "All-up weight includes the drone, node, mount, release hardware and every attachment; an external load must be secure and must not adversely affect flight characteristics or controllability.",
                ]
            )
            if vlos == "no":
                waivers.append(
                    "Beyond visual line of sight: keep within visual line of sight or apply for an FAA Part 107 waiver before flight."
                )
            if people == "yes":
                waivers.append(
                    "Operations over people: use an aircraft that meets a Category 1 to 4 requirement, or apply for an FAA waiver before flight."
                )
            if altitude > PART_107_MAX_ALTITUDE_FT:
                waivers.append(
                    "Flight above 400 ft above ground level: use the structure exception within 400 ft of a structure and no higher than 400 ft above its top, or apply for an FAA waiver."
                )
        else:
            requirements.extend(
                [
                    "Fly only for pure recreation. If the flight is for work, a business, a farm, a nonprofit or a community network, Part 107 likely applies even when no money changes hands.",
                    "Take and carry proof of The Recreational UAS Safety Test (TRUST).",
                    "Follow the safety guidelines of an FAA-recognized community-based organization.",
                    "Fly at or below 400 ft in Class G airspace, get FAA authorization in controlled airspace, keep the drone within visual line of sight or use a co-located visual observer, give way to and do not interfere with other aircraft, and broadcast Remote ID when required.",
                    "Weigh the drone: register and mark it if it weighs 250 g (0.55 lb) or more. A drone under 250 g is exempt from registration only when flown under the Exception for Limited Recreational Operations.",
                    "Do not drop an object in a way that could injure people or damage property; if the flight is not purely recreational, Part 107's drop rule (14 CFR 107.23(b)) applies.",
                ]
            )
            if vlos == "no":
                warnings.append(
                    "The recreational exception requires the drone to stay within visual line of sight or with a co-located visual observer. If you need beyond-visual-line-of-sight flight, Part 107 with a waiver may apply."
                )
            if people == "yes":
                warnings.append(
                    "Recreational flights must not fly over people. If you need to fly over people, Part 107 operations-over-people rules or a waiver may apply."
                )
            if altitude > PART_107_MAX_ALTITUDE_FT:
                warnings.append(
                    "The recreational exception keeps flights at or below 400 ft above ground level in Class G airspace. Part 107 structure rules or a waiver may be needed for higher flight."
                )

        if clean_purpose == "business" and sub_250g is True:
            warnings.append(
                "A drone under 250 g (0.55 lb) does not avoid Part 107 for business or work use. All drones flown under Part 107 must be registered, and the remote pilot needs a certificate, regardless of weight."
            )
        if clean_purpose == "unsure":
            warnings.append(
                "When unsure, follow Part 107. If any part of the flight is for work, business or an organization, Part 107 applies, even under 250 g."
            )
        if clean_purpose == "recreational":
            warnings.append(
                "The recreational exception applies only to flights flown purely for fun. Deploying a repeater for a business, farm, nonprofit, community network or anyone else may be non-recreational work, so Part 107 may apply even without payment."
            )
        if not weight_known:
            warnings.append(
                "All-up weight is unknown. Weigh the drone with the node, mount and release hardware attached before deciding registration and weight rules."
            )
        if over_small_uas and weight is not None:
            blockers.append(
                f"All-up weight {weight:g} g is at or above 55 lb (24,947.6 g), outside the Part 107 small UAS limit. Do not plan this as a Part 107 small UAS flight without expert help."
            )
        if drop in ("yes", "unknown"):
            if drop == "unknown":
                warnings.append(
                    "Confirm whether the mission drops an object from the drone."
                )
            warnings.append(
                "A dropped node is an object dropped from an aircraft. Under Part 107, do not drop it in a manner that creates an undue hazard to persons or property (14 CFR 107.23(b)); check the drop zone and keep people and property clear."
            )
        if controlled == "yes":
            warnings.append(
                "Controlled airspace: get FAA authorization (for example through LAANC or FAA DroneZone) before flight."
            )
        elif controlled == "unknown":
            warnings.append(
                "Airspace class is not confirmed. Get FAA authorization before flying in Class B, C, D or surface Class E airspace."
            )
        if vlos == "unknown":
            warnings.append("Confirm visual line of sight before any flight.")
        if people == "unknown":
            warnings.append(
                "Confirm the flight path and drop zone are not over people."
            )
        if night_op == "yes":
            warnings.append(
                "Night operations need anti-collision lighting visible for 3 statute miles (14 CFR 107.29), plus careful checks of local rules."
            )
        elif night_op == "unknown":
            warnings.append(
                "Confirm whether any part of the flight is at night; night operations need anti-collision lighting visible for 3 statute miles."
            )
        if altitude > PART_107_MAX_ALTITUDE_FT:
            warnings.append(
                f"Planned altitude {altitude:g} ft is above 400 ft above ground level. Under Part 107 this needs the structure exception (within 400 ft of a structure and not above 400 ft above its top) or a waiver."
            )
        if part_107_required and drop != "no":
            warnings.append(
                "Part 107 does not allow carrying hazardous material without an FAA exemption; check the battery and node materials before any real flight."
            )
        warnings.append(
            "This is general guidance, not legal advice, flight approval or FAA authorization. Check current FAA rules, airspace, weather and local laws, and ask the FAA or a qualified adviser when unsure."
        )

        if part_107_required and certificate != "yes":
            missing.append(
                "Remote pilot certificate with a small UAS rating (or direct supervision by a holder) is not confirmed."
            )
        if registration_required is True and registered_answer != "yes":
            missing.append("FAA registration and marking of the drone is not confirmed.")
        if trust_required and trust != "yes":
            missing.append("TRUST test proof is not confirmed.")
        if controlled == "yes":
            missing.append(
                "FAA airspace authorization is needed before flight in Class B, C, D or surface Class E airspace."
            )
        elif controlled == "unknown":
            missing.append(
                "Airspace class is not confirmed; get FAA authorization before controlled airspace."
            )
        if vlos == "unknown":
            missing.append("Visual line of sight is not confirmed.")
        if people == "unknown":
            missing.append(
                "Whether the flight or drop zone is over people is not confirmed."
            )
        if night_op == "unknown":
            missing.append(
                "Whether any part of the flight is at night is not confirmed."
            )
        if drop == "unknown":
            missing.append("Whether the mission drops an object is not confirmed.")
        if part_107_required:
            if vlos == "no":
                missing.append(
                    "VLOS is not met; a Part 107 BVLOS waiver is needed before flight."
                )
            if people == "yes":
                missing.append(
                    "Operations-over-people compliance or a waiver is needed before flight."
                )
            if altitude > PART_107_MAX_ALTITUDE_FT:
                missing.append(
                    "Flight is above 400 ft AGL; the structure exception or a waiver is needed."
                )
        if not weight_known:
            missing.append(
                "All-up weight is not known; weigh the drone with the node, mount and release hardware attached."
            )

        if part_107_required:
            rule_detail = (
                "Part 107 applies to work or business flights, paid or unpaid, and even when the drone weighs under 250 g."
            )
        else:
            rule_detail = (
                "The recreational exception applies only to flights flown purely for fun. If the flight serves a business, farm, organization or community network, treat it as Part 107."
            )
        if part_107_required:
            credential_detail = (
                "A remote pilot certificate with a small UAS rating (or direct supervision by a holder) is required. Register and mark the drone in FAADroneZone regardless of weight, and comply with Remote ID."
            )
        elif registration_required is True:
            credential_detail = (
                "Take and carry proof of TRUST. Register and mark the drone because it weighs 250 g or more, and comply with Remote ID."
            )
        elif registration_required is False:
            credential_detail = (
                "Take and carry proof of TRUST. Registration is not required only for a drone under 250 g flown under the recreational exception; comply with Remote ID when required."
            )
        else:
            credential_detail = (
                "Take and carry proof of TRUST. Weigh the drone to see whether registration is required; comply with Remote ID when required."
            )
        steps = [
            {"step": 1, "title": "Choose the rule set", "detail": rule_detail},
            {
                "step": 2,
                "title": "Weigh the whole aircraft",
                "detail": (
                    "Weigh the drone with the node, mount and release hardware attached. Under Part 107, every drone must be registered, even under 250 g. A small UAS under Part 107 must weigh less than 55 lb (24,947.6 g)."
                ),
            },
            {
                "step": 3,
                "title": "Certificate, registration and Remote ID",
                "detail": credential_detail,
            },
            {
                "step": 4,
                "title": "Airspace and altitude",
                "detail": (
                    "Use the structure exception or a waiver for flight above 400 ft AGL. Get FAA authorization before controlled airspace. Stay at or below 400 ft in Class G."
                ),
            },
            {
                "step": 5,
                "title": "Operating limits and waivers",
                "detail": (
                    "Check visual line of sight, altitude, weather, speed, operations over people and night lighting. Apply for each FAA waiver you need before flight."
                ),
            },
            {
                "step": 6,
                "title": "Payload drop and people",
                "detail": (
                    "Keep people and property clear of the drop zone. Do not drop the node in a way that creates an undue hazard; attachments count in all-up weight."
                ),
            },
            {
                "step": 7,
                "title": "Human launch check",
                "detail": (
                    "After a person checks the plan, wind, airspace, people, geofence, battery and failsafe, record launch-confirm. The simulator never launches or moves a flight on its own and never pursues or tracks anyone."
                ),
            },
            {
                "step": 8,
                "title": "Confirm before any real flight",
                "detail": (
                    "This wizard is guidance only, not legal advice or FAA authorization. Check the FAA sources and get expert help when unsure."
                ),
            },
        ]

        if clean_purpose == "business":
            message = (
                "Part 107 applies to work or business use, even when the drone weighs under 250 g. You need a remote pilot certificate and FAA registration. This tool does not authorize or approve a flight."
            )
        elif clean_purpose == "unsure":
            message = (
                "When unsure, follow Part 107. If any part of the flight is for work, business or an organization, Part 107 applies, even under 250 g. This tool does not authorize or approve a flight."
            )
        else:
            message = (
                "Pure recreational flight may use the recreational exception with TRUST. Work, business or community use needs Part 107. This tool does not authorize or approve a flight."
            )
        return {
            "ok": True,
            "purpose": clean_purpose,
            "all_up_weight_g": weight,
            "weight_known": weight_known,
            "sub_250g": sub_250g,
            "part_107_required": part_107_required,
            "recreational_exception": recreational,
            "remote_pilot_certificate_required": remote_pilot_certificate_required,
            "registration_required": registration_required,
            "trust_required": trust_required,
            "remote_id_required": remote_id_required,
            "small_uas_under_55_lb": (not over_small_uas) if weight_known else None,
            "airspace_authorization_required": airspace_authorization_required,
            "waivers_required": waivers,
            "requirements": requirements,
            "missing_or_unconfirmed": missing,
            "blockers": blockers,
            "warnings": warnings,
            "answers": {
                "altitude_ft": altitude,
                "controlled_airspace": controlled,
                "visual_line_of_sight": vlos,
                "over_people": people,
                "night": night_op,
                "payload_drop": drop,
                "pilot_certificate": certificate,
                "registered": registered_answer,
                "trust_test": trust,
            },
            "steps": steps,
            "message": message,
            "simulation_only": True,
            "not_legal_advice": True,
            "flight_approval": False,
            "human_launch_confirmation_required": True,
            "autonomous_flight": False,
            "autonomous_pursuit": False,
            "limits": PART_107_LIMITS,
            "sources": source_records(PART_107_SOURCE_IDS),
        }

    # -- read-only views -------------------------------------------------
    def list_runs(
        self, *, limit: Any = 50, redact: bool = True
    ) -> List[Dict[str, Any]]:
        count = _integer(limit, "limit", minimum=1, maximum=200)
        state = self._load()
        out: List[Dict[str, Any]] = []
        for row in state["runs"][-count:][::-1]:
            item = self._redact_run_row(row) if redact else dict(row)
            out.append(item)
        return out

    def status(self) -> Dict[str, Any]:
        state = self._load()
        plan = self._current_plan(state)
        runs = state["runs"]
        now_seconds = _clock_seconds(self.clock)
        pending = [
            row
            for row in runs
            if row.get("kind") == "deploy"
            and row.get("released") is True
            and row.get("node_status") in ("deployed", "checked_in", "checkin_missed")
        ]
        pending_nodes = []
        for row in pending:
            last_heard = row.get("last_checkin_at") or row.get("created_at") or ""
            fresh = checkin_freshness(last_heard, now_seconds)
            pending_nodes.append(
                {
                    "run_id": row.get("id", ""),
                    "site_label": redact_site_label(row.get("site_label", "")),
                    "site_label_redacted": True,
                    "radio": row.get("radio", ""),
                    "node_status": row.get("node_status", ""),
                    "deployed_at": row.get("created_at", ""),
                    "last_checkin_at": row.get("last_checkin_at", ""),
                    "last_checkin_missed_at": row.get("last_checkin_missed_at", ""),
                    **fresh,
                }
            )
        landed_drone = [
            row
            for row in runs
            if row.get("kind") == "deploy"
            and row.get("node_status") == "with_landed_drone"
        ]
        hidden_plans = sum(1 for row in state["plans"] if row.get("active") is not True)
        open_markers = [row for row in state["markers"] if row.get("status") == "open"]
        marker_rows = []
        for row in open_markers:
            item = dict(row)
            item["site_label"] = redact_site_label(item.get("site_label"))
            item["site_label_redacted"] = True
            marker_rows.append(item)
        gate = state["launch_gate"]
        deploy_ready = self._gate_current(gate.get("deploy"), state, now_seconds)
        retrieve_ready = self._gate_current(gate.get("retrieve"), state, now_seconds)
        latest_run = self._redact_run_row(runs[-1]) if runs else None
        weather = state.get("weather") if isinstance(state.get("weather"), Mapping) else None
        surveys = state.get("surveys") or []
        drop_zones = state.get("drop_zones") or []
        active_survey_id = str(plan.get("survey_id") or "") if plan else ""
        matching_zones = [
            row
            for row in drop_zones
            if plan and row.get("site_label") == plan.get("site_label")
        ]
        plan_out = None
        if plan is not None:
            plan_out = self._with_flags(plan)
            plan_out["site_label"] = redact_site_label(plan_out.get("site_label"))
            plan_out["site_label_redacted"] = True
        return {
            "ok": True,
            "plan": plan_out,
            "plan_visible": plan is not None,
            "plan_count": len(state["plans"]),
            "hidden_plan_count": hidden_plans,
            "run_count": len(runs),
            "checkin_count": len(state["checkins"]),
            "pending_node_count": len(pending),
            "pending_nodes": pending_nodes,
            "landed_drone_node_count": len(landed_drone),
            "open_marker_count": len(open_markers),
            "markers": marker_rows,
            "launch_confirmation_ready": deploy_ready,
            "launch_confirmations_ready": {
                "deploy": deploy_ready,
                "retrieve": retrieve_ready,
            },
            "latest_launch_confirmation": (
                dict(gate["deploy"]) if deploy_ready and gate.get("deploy") else None
            ),
            "launch_confirmation_ttl_seconds": LAUNCH_CONFIRM_TTL_SECONDS,
            "weather": dict(weather) if weather else None,
            "survey_count": len(surveys),
            "drop_zone_count": len(drop_zones),
            "active_survey_id": active_survey_id,
            "has_site_survey": bool(active_survey_id),
            "has_clear_drop_zone": bool(
                matching_zones and matching_zones[-1].get("clear") is True
            ),
            "human_launch_confirmation_required": True,
            "autonomous_flight": False,
            "autonomous_pursuit": False,
            "latest_run": latest_run,
            "latest_checkin": dict(state["checkins"][-1]) if state["checkins"] else None,
            "simulation_only": True,
            "real_drone_flown": False,
            "drone_owned": False,
            "hardware_control": False,
            "network_used": False,
            "real_radio_used": False,
            "gps_required": False,
            "gps_only_navigation_allowed": False,
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
            "sources": self.sources(),
        }

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = ["Drone Repeater Deployment Simulator (simulation only; no drone owned or flown)"]
        plan = data.get("plan")
        if isinstance(plan, Mapping):
            lines.append(
                f"Active plan: {plan.get('id')}  site={plan.get('site_label')}  "
                f"{plan.get('structure')} top {plan.get('mount_height_m')} m  "
                f"distance {plan.get('distance_m')} m  radio={plan.get('radio')}"
            )
            lines.append(
                f"Cruise {plan.get('cruise_alt_m')} m  release {plan.get('release_alt_m')} m  "
                f"limits wind {plan.get('wind_limit_mps')} m/s gust {plan.get('gust_limit_mps')} m/s  "
                f"reserve {plan.get('reserve_pct')}%  low battery {plan.get('low_battery_pct')}%  "
                f"failsafe {plan.get('failsafe')}"
            )
            lines.append(
                f"Geofence {plan.get('geofence_m')} m around launch  "
                f"(site {plan.get('distance_m')} m from launch)"
            )
            lines.append(
                "Non-GPS fallbacks: "
                + ", ".join(plan.get("nav_fallbacks") or [])
                + "  (GPS-only navigation is refused)"
            )
        else:
            lines.append("Active plan: none. Run plan-set first.")
        lines.append(
            f"Runs: {data.get('run_count')}  Pending simulated nodes: "
            f"{data.get('pending_node_count')}  Check-ins: {data.get('checkin_count')}"
        )
        gates = data.get("launch_confirmations_ready") or {}
        lines.append(
            f"Human launch confirmation ready: deploy={bool(gates.get('deploy'))}  "
            f"retrieve={bool(gates.get('retrieve'))}  "
            f"Open retrieval markers: {data.get('open_marker_count')}  "
            "(a person must run launch-confirm before a simulated flight)"
        )
        for row in data.get("markers") or []:
            lines.append(
                f"  marker {row.get('id')}  kind={row.get('kind')}  "
                f"site={row.get('site_label')}  landed_at={row.get('landed_at')}  "
                f"status={row.get('status')}  run={row.get('run_id')}"
            )
        for row in data.get("pending_nodes") or []:
            lines.append(
                f"  node {row.get('run_id')}  site={row.get('site_label')}  "
                f"radio={row.get('radio')}  status={row.get('node_status')}  "
                f"last heard {row.get('last_heard_display', 'unknown')}  "
                f"stale={bool(row.get('last_heard_stale'))}"
            )
        if data.get("landed_drone_node_count"):
            lines.append(
                "Nodes with the simulated drone that landed away from launch: "
                f"{data.get('landed_drone_node_count')}"
            )
        latest = data.get("latest_run")
        if isinstance(latest, Mapping):
            lines.append(
                f"Latest run: {latest.get('id')}  {latest.get('kind')}  "
                f"outcome={latest.get('outcome')}  released={latest.get('released')}  "
                f"battery end {latest.get('battery_end_pct')}%"
            )
            decision = latest.get("failsafe_decision")
            if isinstance(decision, Mapping):
                lines.append(
                    f"Latest failsafe decision: {decision.get('action')}  "
                    f"({decision.get('why')})"
                )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "plan-set",
            "site-survey",
            "plan-list",
            "weather",
            "drop-zone",
            "launch-confirm",
            "simulate",
            "checkin",
            "retrieve",
            "markers",
            "marker-resolve",
            "limits",
            "range",
            "runs",
            "status",
            "privacy",
            "archive",
            "part-107",
            "safety",
            "sources",
        ],
        help=(
            "plan-set, site-survey, plan-list, weather, drop-zone, launch-confirm, "
            "simulate, checkin, retrieve, markers, marker-resolve, limits, range, "
            "runs, status, privacy, archive, part-107, safety or sources"
        ),
    )
    parser.add_argument("value", nargs="?", default="", help="plan-set or site-survey: site label")
    parser.add_argument("--structure", default="tree", help="plan-set: tree or mast")
    parser.add_argument("--mount-height-m", dest="mount_height_m", default="", help="plan-set or range: tree top or mast height in metres")
    parser.add_argument("--distance-m", dest="distance_m", default="300", help="plan-set: horizontal distance from launch in metres")
    parser.add_argument("--geofence-m", dest="geofence_m", default="", help="plan-set: geofence radius around launch in metres (default distance plus 100)")
    parser.add_argument("--radio", default="meshtastic", help="plan-set: meshtastic or meshcore")
    parser.add_argument("--cruise-alt-m", dest="cruise_alt_m", default="35", help="plan-set: cruise altitude in metres")
    parser.add_argument("--release-alt-m", dest="release_alt_m", default="", help="plan-set: release or pickup altitude in metres (default mount plus 4)")
    parser.add_argument("--cruise-speed-mps", dest="cruise_speed_mps", default="8", help="plan-set: cruise speed in metres per second")
    parser.add_argument("--climb-speed-mps", dest="climb_speed_mps", default="3", help="plan-set: climb speed in metres per second")
    parser.add_argument("--wind-limit-mps", dest="wind_limit_mps", default="8", help="plan-set: sustained wind limit in metres per second")
    parser.add_argument("--gust-limit-mps", dest="gust_limit_mps", default="11", help="plan-set: gust limit in metres per second")
    parser.add_argument("--reserve-pct", dest="reserve_pct", default="20", help="plan-set: battery reserve percent")
    parser.add_argument("--low-battery-pct", dest="low_battery_pct", default="", help="plan-set: low-battery failsafe threshold percent (default reserve plus 8)")
    parser.add_argument("--failsafe", default="return", help="plan-set: failsafe action return or land")
    parser.add_argument("--link-loss-timeout-s", dest="link_loss_timeout_s", default="5", help="plan-set: seconds to wait after link loss before failsafe")
    parser.add_argument("--hover-s", dest="hover_s", default="20", help="plan-set: site hover seconds for release or pickup")
    parser.add_argument("--landmarks", default="3", help="plan-set: known landmarks for landmark fallback (0 to 20)")
    parser.add_argument("--mesh-relays", dest="mesh_relays", default="2", help="plan-set: known mesh relays for mesh fallback (0 to 20)")
    parser.add_argument("--nav-fallbacks", dest="nav_fallbacks", default="optical-flow,landmark,mesh", help="plan-set: comma list of non-GPS fallbacks (optical-flow, landmark, mesh)")
    parser.add_argument("--wind-uncertainty-mps", dest="wind_uncertainty_mps", default="0", help="plan-set: owner-set wind uncertainty range in metres per second")
    parser.add_argument("--hover-uncertainty-s", dest="hover_uncertainty_s", default="0", help="plan-set: owner-set hover time uncertainty range in seconds")
    parser.add_argument("--battery-uncertainty-pct", dest="battery_uncertainty_pct", default="0", help="plan-set: owner-set battery uncertainty range in percent")
    parser.add_argument("--wind-mps", dest="wind_mps", default="", help="weather, simulate or retrieve: sustained wind in metres per second (default saved weather or 3)")
    parser.add_argument("--gust-mps", dest="gust_mps", default="", help="weather, simulate or retrieve: gust in metres per second (default wind plus 2)")
    parser.add_argument("--wind-direction", dest="wind_direction", default="steady", help="simulate or retrieve: steady, headwind, tailwind or crosswind relative to outbound")
    parser.add_argument("--outbound-wind-mps", dest="outbound_wind_mps", default="", help="simulate or retrieve: measured outbound leg headwind in metres per second")
    parser.add_argument("--return-wind-mps", dest="return_wind_mps", default="", help="simulate or retrieve: measured return leg headwind in metres per second")
    parser.add_argument("--air-temp-c", dest="air_temp_c", default="", help="weather, simulate or retrieve: air temperature in Celsius (cold battery penalty)")
    parser.add_argument("--battery-pct", dest="battery_pct", default="80", help="simulate or retrieve: starting battery percent")
    parser.add_argument("--fault", default="none", help="simulate or retrieve: none, link-loss, low-battery, gps-loss, gust or geofence")
    parser.add_argument("--fault-phase", dest="fault_phase", default="outbound", help="simulate or retrieve: outbound, site or return")
    parser.add_argument("--heard", default="yes", help="checkin: heard over the simulated mesh, yes or no")
    parser.add_argument("--hops", default="1", help="checkin: simulated mesh hops (1 to 8)")
    parser.add_argument("--run", default="", help="checkin, retrieve or launch-confirm: deployment run id (default latest)")
    parser.add_argument("--note", default="", help="plan-set, weather or checkin: short note")
    parser.add_argument("--canopy-height-m", dest="canopy_height_m", default="", help="drop-zone: canopy height in metres")
    parser.add_argument("--clear-radius-m", dest="clear_radius_m", default="", help="drop-zone: clear drop radius in metres")
    parser.add_argument("--people-below", dest="people_below", default="", help="drop-zone: people below, yes or no")
    parser.add_argument("--animals-below", dest="animals_below", default="", help="drop-zone: animals below, yes or no")
    parser.add_argument("--power-lines", dest="power_lines", default="", help="drop-zone: power lines present, yes or no")
    parser.add_argument("--roads", dest="roads", default="", help="drop-zone: road present, yes or no")
    parser.add_argument("--water", dest="water", default="", help="drop-zone: water present, yes or no")
    parser.add_argument("--landowner-permission", dest="landowner_permission", default="", help="drop-zone or site-survey: landowner permission, yes or no")
    parser.add_argument("--structure-health", dest="structure_health", default="", help="site-survey: tree or mast health good, fair, poor or unknown")
    parser.add_argument("--access", default="", help="site-survey: access description")
    parser.add_argument("--owner-permission", dest="owner_permission", default="", help="site-survey: owner permission yes, no or unknown")
    parser.add_argument("--hazards", default="", help="site-survey: nearby hazards description")
    parser.add_argument("--photo", dest="photos", action="append", default=[], help="site-survey: photo file to hash and copy (repeatable)")
    parser.add_argument("--antenna-height-m", dest="antenna_height_m", default="0.5", help="range: antenna height above the mount in metres")
    parser.add_argument("--tx-power-dbm", dest="tx_power_dbm", default="20", help="range: node transmit power in dBm")
    parser.add_argument("--node-power-mw", dest="node_power_mw", default="", help="range: node transmit power in milliwatts (overrides dBm)")
    parser.add_argument("--radio-preset", dest="radio_preset", default="long-fast", help="range: short-fast, medium-fast, long-fast or long-slow")
    parser.add_argument("--terrain-penalty-pct", dest="terrain_penalty_pct", default="20", help="range: rough terrain penalty percent (0 to 80)")
    parser.add_argument("--older-than-days", dest="older_than_days", default="90", help="privacy or archive: old-run age in days")
    parser.add_argument("--mode", default="archive", help="archive: archive or clear")
    parser.add_argument("--limit", default="50", help="runs: number of rows (1 to 200)")
    parser.add_argument("--all", dest="include_all", action="store_true", help="plan-list or markers: include hidden or resolved rows")
    parser.add_argument("--marker", default="", help="marker-resolve: retrieval marker id")
    check_aliases = {
        "check_plan_limits": ["--check-plan-and-limits"],
        "check_wind_gust": ["--check-measured-wind-and-gust"],
        "check_payload_mount": ["--check-payload-and-mount", "--check-payload-and-mount-secure"],
        "check_battery": ["--check-battery-level"],
        "check_failsafe": ["--check-failsafe-set"],
    }
    for _key, _dest, _label in PREFLIGHT_CHECKS:
        option = "--" + _dest.replace("_", "-")
        parser.add_argument(
            option,
            *check_aliases.get(_dest, []),
            dest=_dest,
            default="",
            help=f"launch-confirm: person checked {_label}, yes or no",
        )
    parser.add_argument("--confirmed", default="", help="marker-resolve or archive: yes from a person who confirmed the action")
    parser.add_argument("--for", dest="flight_kind", default="deploy", help="launch-confirm: deploy or retrieve")
    parser.add_argument("--purpose", default="unsure", help="part-107: business, recreational or unsure")
    parser.add_argument("--weight-g", dest="weight_g", default="", help="part-107: all-up weight in grams including node, mount and release hardware")
    parser.add_argument("--altitude-ft", dest="altitude_ft", default="400", help="part-107: planned highest altitude in feet above ground (0 to 5000)")
    parser.add_argument("--controlled-airspace", dest="controlled_airspace", default="unknown", help="part-107: yes, no or unknown")
    parser.add_argument("--visual-line-of-sight", dest="visual_line_of_sight", default="unknown", help="part-107: yes, no or unknown")
    parser.add_argument("--over-people", dest="over_people", default="unknown", help="part-107: yes, no or unknown")
    parser.add_argument("--night", default="unknown", help="part-107: yes, no or unknown")
    parser.add_argument("--payload-drop", dest="payload_drop", default="yes", help="part-107: yes, no or unknown")
    parser.add_argument("--pilot-certificate", dest="pilot_certificate", default="unknown", help="part-107: remote pilot certificate held, yes, no or unknown")
    parser.add_argument("--registered", default="unknown", help="part-107: drone registered and marked, yes, no or unknown")
    parser.add_argument("--trust-test", dest="trust_test", default="unknown", help="part-107: TRUST test proof held, yes, no or unknown")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_events(run: Mapping[str, Any]) -> None:
    for event in run.get("events") or []:
        detail = f"  {event.get('detail')}" if event.get("detail") else ""
        print(f"  t={event.get('t')}s  {event.get('phase')}  {event.get('event')}{detail}")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    if action not in (
        "status",
        "safety",
        "sources",
        "part-107",
        "limits",
        "range",
        "privacy",
    ):
        workspace.mkdir(parents=True, exist_ok=True)
    value = str(getattr(args, "value", "") or "").strip()
    sim = DroneRepeaterSimulator(workspace)
    try:
        if action == "site-survey":
            result = sim.site_survey(
                value,
                structure_health=getattr(args, "structure_health", ""),
                access=getattr(args, "access", ""),
                owner_permission=(
                    getattr(args, "owner_permission", "")
                    or getattr(args, "landowner_permission", "")
                ),
                hazards=getattr(args, "hazards", ""),
                photos=getattr(args, "photos", None) or [],
            )
            if as_json:
                print_json(result)
            else:
                survey = result["survey"]
                print(
                    f"Site survey {survey['id']}  site={survey['site_label']}  "
                    f"health={survey['structure_health']}  "
                    f"owner_permission={survey['owner_permission']}  "
                    f"photos={survey['photo_count']}"
                )
                for warning in result.get("warnings") or []:
                    print("WARNING: " + str(warning))
                print(result["message"])
            return 0
        if action == "weather":
            result = sim.weather_set(
                wind_mps=getattr(args, "wind_mps", ""),
                gust_mps=getattr(args, "gust_mps", ""),
                air_temp_c=getattr(args, "air_temp_c", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["weather"]
                print(result["message"])
                print(
                    f"Weather {row['id']}  wind={row['wind_mps']} m/s  "
                    f"gust={row['gust_mps']} m/s  air_temp_c={row['air_temp_c']}"
                )
                for warning in result.get("warnings") or []:
                    print("WARNING: " + str(warning))
            return 0
        if action == "drop-zone":
            result = sim.drop_zone_set(
                site_label=value,
                canopy_height_m=getattr(args, "canopy_height_m", ""),
                clear_radius_m=getattr(args, "clear_radius_m", ""),
                people_below=getattr(args, "people_below", ""),
                animals_below=getattr(args, "animals_below", ""),
                power_lines=getattr(args, "power_lines", ""),
                roads=getattr(args, "roads", ""),
                water=getattr(args, "water", ""),
                landowner_permission=(
                    getattr(args, "landowner_permission", "")
                    or getattr(args, "owner_permission", "")
                ),
            )
            if as_json:
                print_json(result)
            else:
                row = result["drop_zone"]
                print(
                    f"Drop zone {row['id']}  clear={row['clear']}  "
                    f"radius={row['clear_radius_m']} m  "
                    f"canopy={row['canopy_height_m']} m"
                )
                for warning in result.get("warnings") or []:
                    print("WARNING: " + str(warning))
                print(result["message"])
            return 0
        if action == "limits":
            result = sim.limits()
            if as_json:
                print_json(result)
            else:
                print(
                    f"No-go limits for plan {result['plan_id']} (read-only): "
                    f"highest wind {result['highest_wind_mps']} m/s, "
                    f"lowest battery {result['lowest_battery_pct']}%, "
                    f"longest hover {result['longest_hover_s']} s"
                )
                print(result["basis"])
                print(result["message"])
            return 0
        if action == "range":
            result = sim.mesh_range(
                mount_height_m=getattr(args, "mount_height_m", ""),
                antenna_height_m=getattr(args, "antenna_height_m", "0.5"),
                tx_power_dbm=getattr(args, "tx_power_dbm", "20"),
                node_power_mw=getattr(args, "node_power_mw", ""),
                radio_preset=getattr(args, "radio_preset", "long-fast"),
                terrain_penalty_pct=getattr(args, "terrain_penalty_pct", "20"),
            )
            if as_json:
                print_json(result)
            else:
                print(
                    f"Rough mesh range estimate: {result['range_m']} m "
                    f"({result['range_km']} km) at antenna {result['antenna_agl_m']} m AGL, "
                    f"preset {result['radio_preset']}, {result['node_power_dbm']} dBm, "
                    f"terrain penalty {result['terrain_penalty_pct']}%"
                )
                print(result["message"])
            return 0
        if action == "privacy":
            result = sim.privacy_review(
                older_than_days=getattr(args, "older_than_days", "90")
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
                print(
                    f"State file: {result['state_file_relative']}  "
                    f"encrypted={result['encrypted']}  "
                    f"readable_by_other_local_accounts={result['readable_by_other_local_accounts']}"
                )
                retention = result["retention"]
                print(
                    f"Runs: {retention['run_count']}  old runs: "
                    f"{retention['old_run_count']} (older than {retention['older_than_days']} days)"
                )
                for warning in result.get("warnings") or []:
                    print("WARNING: " + str(warning))
            return 0
        if action == "archive":
            result = sim.archive_runs(
                older_than_days=getattr(args, "older_than_days", "90"),
                mode=getattr(args, "mode", "archive"),
                confirmed=getattr(args, "confirmed", ""),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
                print(
                    f"Mode: {result['mode']}  archived: {result['archived_count']}  "
                    f"cleared: {result['cleared_count']}  "
                    f"remaining runs: {result['remaining_run_count']}"
                )
            return 0
        if action == "plan-set":
            result = sim.plan_set(
                value,
                structure=getattr(args, "structure", "tree"),
                mount_height_m=getattr(args, "mount_height_m", "12") or "12",
                distance_m=getattr(args, "distance_m", "300"),
                geofence_m=getattr(args, "geofence_m", ""),
                radio=getattr(args, "radio", "meshtastic"),
                cruise_alt_m=getattr(args, "cruise_alt_m", "35"),
                release_alt_m=getattr(args, "release_alt_m", ""),
                cruise_speed_mps=getattr(args, "cruise_speed_mps", "8"),
                climb_speed_mps=getattr(args, "climb_speed_mps", "3"),
                wind_limit_mps=getattr(args, "wind_limit_mps", "8"),
                gust_limit_mps=getattr(args, "gust_limit_mps", "11"),
                reserve_pct=getattr(args, "reserve_pct", "20"),
                low_battery_pct=getattr(args, "low_battery_pct", ""),
                failsafe=getattr(args, "failsafe", "return"),
                link_loss_timeout_s=getattr(args, "link_loss_timeout_s", "5"),
                hover_s=getattr(args, "hover_s", "20"),
                landmarks=getattr(args, "landmarks", "3"),
                mesh_relays=getattr(args, "mesh_relays", "2"),
                nav_fallbacks=getattr(args, "nav_fallbacks", "optical-flow,landmark,mesh"),
                wind_uncertainty_mps=getattr(args, "wind_uncertainty_mps", "0"),
                hover_uncertainty_s=getattr(args, "hover_uncertainty_s", "0"),
                battery_uncertainty_pct=getattr(args, "battery_uncertainty_pct", "0"),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                plan = result["plan"]
                print(
                    f"Saved drone repeater plan {plan['id']}  site={plan['site_label']}  "
                    f"{plan['structure']} top {plan['mount_height_m']} m  "
                    f"radio={plan['radio']}  fallbacks={','.join(plan['nav_fallbacks'])}"
                )
                for warning in result.get("warnings") or []:
                    print("WARNING: " + str(warning))
                print("Simulation only. No drone was flown or controlled.")
            return 0
        if action == "plan-list":
            list_rows = sim.list_plans(
                include_hidden=bool(getattr(args, "include_all", False))
            )
            if as_json:
                print_json({"ok": True, "plans": list_rows})
            elif not list_rows:
                print("No active drone repeater plan is saved.")
            else:
                for row in list_rows:
                    if row.get("content_hidden"):
                        print(f"{row.get('id')}  hidden or superseded plan")
                    else:
                        print(
                            f"{row['id']}  site={row['site_label']}  "
                            f"{row['structure']} top {row['mount_height_m']} m  "
                            f"fallbacks={','.join(row['nav_fallbacks'])}"
                        )
            return 0
        if action == "simulate":
            result = sim.simulate(
                wind_mps=getattr(args, "wind_mps", ""),
                gust_mps=getattr(args, "gust_mps", ""),
                battery_pct=getattr(args, "battery_pct", "80"),
                fault=getattr(args, "fault", "none"),
                fault_phase=getattr(args, "fault_phase", "outbound"),
                wind_direction=getattr(args, "wind_direction", "steady"),
                outbound_wind_mps=getattr(args, "outbound_wind_mps", ""),
                return_wind_mps=getattr(args, "return_wind_mps", ""),
                air_temp_c=getattr(args, "air_temp_c", ""),
            )
            if as_json:
                print_json(result)
            else:
                run = result["run"]
                print(
                    f"Simulated deployment {run['id']}  outcome={run['outcome']}  "
                    f"flight_go={run['flight_go']}  released={run['released']}  "
                    f"node_status={run['node_status']}"
                )
                print(
                    f"Battery {run['battery_start_pct']}% to {run['battery_end_pct']}%  "
                    f"estimated use {run['estimated_energy_pct']}%  "
                    f"duration {run['duration_s']} s"
                )
                _print_events(run)
                for warning in result.get("warnings") or []:
                    print("WARNING: " + str(warning))
                print(result["message"])
            return 0
        if action == "checkin":
            result = sim.checkin(
                heard=getattr(args, "heard", "yes"),
                hops=getattr(args, "hops", "1"),
                run_id=getattr(args, "run", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["checkin"]
                print(result["message"])
                print(
                    f"Check-in {row['id']}  run={row['run_id']}  radio={row['radio']}  "
                    f"heard={row['heard']}  hops={row['hops']}  node_status={row['node_status']}"
                )
                for warning in result.get("warnings") or []:
                    print("WARNING: " + str(warning))
            return 0
        if action == "retrieve":
            result = sim.retrieve(
                run_id=getattr(args, "run", ""),
                wind_mps=getattr(args, "wind_mps", ""),
                gust_mps=getattr(args, "gust_mps", ""),
                battery_pct=getattr(args, "battery_pct", "80"),
                fault=getattr(args, "fault", "none"),
                fault_phase=getattr(args, "fault_phase", "outbound"),
                wind_direction=getattr(args, "wind_direction", "steady"),
                outbound_wind_mps=getattr(args, "outbound_wind_mps", ""),
                return_wind_mps=getattr(args, "return_wind_mps", ""),
                air_temp_c=getattr(args, "air_temp_c", ""),
            )
            if as_json:
                print_json(result)
            else:
                run = result["run"]
                print(
                    f"Simulated retrieval {run['id']}  outcome={run['outcome']}  "
                    f"flight_go={run['flight_go']}  picked_up={run['picked_up']}  "
                    f"node_returned={run['node_returned']}"
                )
                print(
                    f"Battery {run['battery_start_pct']}% to {run['battery_end_pct']}%  "
                    f"duration {run['duration_s']} s"
                )
                _print_events(run)
                for warning in result.get("warnings") or []:
                    print("WARNING: " + str(warning))
                print(result["message"])
            return 0
        if action == "launch-confirm":
            checks = {
                key: getattr(args, dest, "")
                for key, dest, _label in PREFLIGHT_CHECKS
            }
            result = sim.launch_confirm(
                flight_kind=getattr(args, "flight_kind", "deploy"),
                confirmed=getattr(args, "confirmed", ""),
                run_id=getattr(args, "run", ""),
                checks=checks,
            )
            if as_json:
                print_json(result)
            else:
                confirmation = result["launch_confirmation"]
                print(result["message"])
                print(
                    f"Launch confirmation {confirmation['id']}  for={confirmation['kind']}  "
                    f"human_confirmed={confirmation['human_confirmed']}  "
                    f"plan={confirmation['plan_id']}"
                )
                print("Simulation only. No real drone was flown or controlled.")
            return 0
        if action == "markers":
            list_rows = sim.list_markers(
                include_all=bool(getattr(args, "include_all", False))
            )
            if as_json:
                print_json({"ok": True, "markers": list_rows})
            elif not list_rows:
                print("No open drone retrieval markers are saved.")
            else:
                for row in list_rows:
                    print(
                        f"{row['id']}  kind={row['kind']}  status={row['status']}  "
                        f"landed_at={row['landed_at']}  site={row['site_label']}  "
                        f"run={row['run_id']}"
                    )
            return 0
        if action == "marker-resolve":
            result = sim.resolve_marker(
                getattr(args, "marker", ""),
                confirmed=getattr(args, "confirmed", ""),
            )
            if as_json:
                print_json(result)
            else:
                row = result["marker"]
                print(result["message"])
                print(
                    f"Marker {row['id']}  status={row['status']}  "
                    f"resolved_at={row['resolved_at']}  "
                    f"open_markers={result['open_marker_count']}"
                )
            return 0
        if action == "part-107":
            result = sim.part_107(
                purpose=getattr(args, "purpose", "unsure"),
                weight_g=getattr(args, "weight_g", ""),
                altitude_ft=getattr(args, "altitude_ft", "400"),
                controlled_airspace=getattr(args, "controlled_airspace", "unknown"),
                visual_line_of_sight=getattr(args, "visual_line_of_sight", "unknown"),
                over_people=getattr(args, "over_people", "unknown"),
                night=getattr(args, "night", "unknown"),
                payload_drop=getattr(args, "payload_drop", "yes"),
                pilot_certificate=getattr(args, "pilot_certificate", "unknown"),
                registered=getattr(args, "registered", "unknown"),
                trust_test=getattr(args, "trust_test", "unknown"),
            )
            if as_json:
                print_json(result)
            else:
                print(result["message"])
                print(
                    f"Part 107 required: {result['part_107_required']}  "
                    f"registration required: {result['registration_required']}  "
                    f"remote pilot certificate required: "
                    f"{result['remote_pilot_certificate_required']}  "
                    f"TRUST required: {result['trust_required']}"
                )
                for item in result["requirements"]:
                    print("REQUIREMENT: " + item)
                for item in result["waivers_required"]:
                    print("WAIVER: " + item)
                for step in result["steps"]:
                    print(f"Step {step['step']}: {step['title']} - {step['detail']}")
                for item in result["blockers"]:
                    print("STOP: " + item)
                for item in result["missing_or_unconfirmed"]:
                    print("NEEDS CHECK: " + item)
                for item in result["warnings"]:
                    print("WARNING: " + item)
                for row in result["sources"]:
                    print(f"SOURCE: {row['publisher']}, {row['title']} ({row['url']})")
                print(result["limits"])
            return 0
        if action == "runs":
            list_rows = sim.list_runs(limit=getattr(args, "limit", "50"))
            if as_json:
                print_json({"ok": True, "runs": list_rows})
            elif not list_rows:
                print("No drone repeater simulation runs are saved.")
            else:
                for row in list_rows:
                    print(
                        f"{row['id']}  {row['kind']}  outcome={row['outcome']}  "
                        f"released={row.get('released')}  node_status={row.get('node_status')}  "
                        f"battery_end={row.get('battery_end_pct')}%"
                    )
            return 0
        if action == "status":
            data = sim.status()
            if as_json:
                print_json(data)
            else:
                print(sim.format_status(data))
            return 0
        if action == "safety":
            block = sim.safety()
            if as_json:
                print_json({"ok": True, **block})
            else:
                print("\n".join(safety_lines(block)))
            return 0
        if action == "sources":
            list_rows = sim.sources()
            if as_json:
                print_json({"ok": True, "sources": list_rows})
            else:
                for row in list_rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        fail("Drone Repeater Deployment Simulator could not finish", "unknown action", as_json)
        return 2
    except DroneRepeaterError as exc:
        fail(
            "Drone Repeater Deployment Simulator could not finish",
            str(exc),
            as_json,
            refused=isinstance(exc, DroneRepeaterRefused),
        )
        return 1 if isinstance(exc, DroneRepeaterRefused) else 2
    except (OSError, ValueError) as exc:
        fail("Drone Repeater Deployment Simulator could not finish", str(exc), as_json)
        return 2


__all__ = [
    "FAULTS",
    "FAULT_PHASES",
    "FAILSAFES",
    "GEOFENCE_MAX_M",
    "GEOFENCE_MIN_MARGIN_M",
    "LAUNCH_CONFIRM_KINDS",
    "LIMITS",
    "MAX_MARKERS",
    "NAV_FALLBACKS",
    "PART_107_ANSWERS",
    "PART_107_LIMITS",
    "PART_107_PURPOSES",
    "PART_107_SOURCE_IDS",
    "PRIVACY_NOTE",
    "RADIOS",
    "SAFETY",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "STATE_FILENAME",
    "STRUCTURES",
    "DroneRepeaterError",
    "DroneRepeaterRefused",
    "DroneRepeaterSimulator",
    "add_arguments",
    "handle_cli",
]
