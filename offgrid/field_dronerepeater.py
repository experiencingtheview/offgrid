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
* state stays under ``.offgrid/field/`` in the workspace and is unencrypted.
"""

from __future__ import annotations

import argparse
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
    rows,
)
from .field_r8common import reject_contact_text
from .field_sources import source_records

STATE_FILENAME = "drone-repeater.json"
SCHEMA_VERSION = 1
MAX_PLANS = 200
MAX_RUNS = 500
MAX_CHECKINS = 2000
MAX_NAME = 120
MAX_NOTE = 400
MAX_CHECKIN_NOTE = 300

STRUCTURES = ("tree", "mast")
RADIOS = ("meshtastic", "meshcore")
NAV_FALLBACKS = ("optical-flow", "landmark", "mesh")
FAILSAFES = ("return", "land")
FAULTS = ("none", "link-loss", "low-battery", "gps-loss", "gust")
FAULT_PHASES = ("outbound", "site", "return")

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
    "nws-wind",
    "fcc-rf-safety",
)

LIMITS = (
    "Drone Repeater Deployment Simulator is a local what-if simulation. It does "
    "not own, fly, arm, release or control a drone, does not use a real GPS "
    "receiver or radio, and has never been tested with Meshtastic, MeshCore or "
    "any aircraft. Flight path, wind, battery, link loss and failsafe results "
    "come from simple arithmetic and fixed simulation defaults, not from "
    "aircraft maker limits, weather data or flight tests. It refuses plans "
    "without at least one non-GPS navigation fallback, but a fallback choice is "
    "only a simulation. Do not use it as a preflight checklist or flight "
    "authorization. Data stays local and unencrypted."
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
        "flight, follow FAA rules: register a drone of 250 grams or more, take "
        "and carry the TRUST test for recreational flight, use Part 107 for "
        "work flights, keep the drone in visual line of sight or use a "
        "co-located observer, stay at or below 400 feet in Class G airspace, "
        "get FAA authorization in controlled airspace and broadcast Remote ID "
        "when required. Check current wind, gusts and airspace before flight. "
        "Use a tested preflight checklist and the aircraft maker's wind, "
        "battery and payload limits, not the defaults in this simulator. Keep "
        "people clear of the flight path and drop zone. Plan a landing spot "
        "away from wires and people. Use a second, non-GPS navigation method "
        "such as optical flow, known landmarks or mesh ranging; do not depend "
        "on GPS alone. A repeater node must follow local radio rules and its "
        "antenna must stay clear of power lines."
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


def _cruise_energy(distance_m: float, wind_mps: float) -> float:
    return distance_m * BATTERY_CRUISE_PCT_PER_M * (1.0 + wind_mps / WIND_ENERGY_DIVISOR)


def _cruise_time(distance_m: float, speed_mps: float, wind_mps: float) -> float:
    ground = max(speed_mps * 0.5, speed_mps - wind_mps * WIND_SPEED_FACTOR)
    return distance_m / ground


def _vertical_energy(start_m: float, end_m: float) -> float:
    delta = end_m - start_m
    if delta >= 0:
        return delta * BATTERY_CLIMB_PCT_PER_M
    return (-delta) * BATTERY_DESCENT_PCT_PER_M


def _mission_energy(plan: Mapping[str, Any], kind: str, wind_mps: float) -> float:
    cruise = float(plan["cruise_alt_m"])
    site_alt = float(plan["release_alt_m"])
    distance = float(plan["distance_m"])
    total = BATTERY_TAKEOFF_PCT + cruise * BATTERY_CLIMB_PCT_PER_M
    total += _cruise_energy(distance, wind_mps)
    total += _vertical_energy(cruise, site_alt)
    total += float(plan["hover_s"]) * BATTERY_HOVER_PCT_PER_S
    total += BATTERY_RELEASE_PCT if kind == "deploy" else BATTERY_PICKUP_PCT
    total += _vertical_energy(site_alt, cruise)
    total += _cruise_energy(distance, wind_mps)
    total += cruise * BATTERY_DESCENT_PCT_PER_M + BATTERY_LAND_PCT
    return total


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
    wind_mps: float,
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
        + _cruise_energy(float(plan["distance_m"]), wind_mps)
        + cruise * BATTERY_DESCENT_PCT_PER_M
        + BATTERY_LAND_PCT
    )


def _failsafe_return_time(plan: Mapping[str, Any], wind_mps: float, position: str) -> float:
    speed = float(plan["cruise_speed_mps"])
    climb_speed = float(plan["climb_speed_mps"])
    cruise = float(plan["cruise_alt_m"])
    if position == "home_air":
        return cruise / climb_speed
    site_alt = float(plan["release_alt_m"])
    return (
        abs(site_alt - cruise) / climb_speed
        + _cruise_time(float(plan["distance_m"]), speed, wind_mps)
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
    battery = float(battery_pct)
    cruise_alt = float(plan["cruise_alt_m"])
    site_alt = float(plan["release_alt_m"])
    distance = float(plan["distance_m"])
    speed = float(plan["cruise_speed_mps"])
    climb_speed = float(plan["climb_speed_mps"])
    hover_s = float(plan["hover_s"])
    reserve = float(plan["reserve_pct"])
    low_threshold = float(plan["low_battery_pct"])
    failsafe_action = str(plan["failsafe"])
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
                plan, altitude_m=altitude_m, wind_mps=wind_mps, range_m=range_m
            )
        nav_log.append({"phase": phase, "mode": mode or "none", "gps_ok": gps_ok})
        return mode

    estimate = _mission_energy(plan, kind, wind_mps)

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
            "battery_end_pct": round(max(0.0, battery), 1),
            "duration_s": round(clock, 1),
            "estimated_energy_pct": round(estimate, 1),
            "events": events,
            "nav_log": nav_log,
            "warnings": warnings,
            "landed_at": landed_at,
            "drone_home": drone_home,
            "gps_ok": gps_ok,
            "node_status": status,
        }

    if wind_mps > float(plan["wind_limit_mps"]) or gust_mps > float(plan["gust_limit_mps"]):
        add_event(
            "preflight",
            "no_go_wind",
            f"sustained wind {wind_mps:g} m/s and gust {gust_mps:g} m/s exceed the "
            f"plan limits of {float(plan['wind_limit_mps']):g} m/s and "
            f"{float(plan['gust_limit_mps']):g} m/s; the simulated flight did not take off",
        )
        return result("no_go_wind", flight_go=False, landed_at="launch", drone_home=True)

    if battery_pct <= low_threshold:
        add_event(
            "preflight",
            "no_go_battery",
            f"battery {battery_pct:.1f}% is at or below the low-battery failsafe "
            f"threshold of {low_threshold:.1f}%; the simulated flight did not take off",
        )
        return result("no_go_battery", flight_go=False, landed_at="launch", drone_home=True)

    if battery_pct - estimate <= low_threshold + 1e-9:
        add_event(
            "preflight",
            "no_go_battery",
            f"battery {battery_pct:.1f}% does not cover the estimated {estimate:.1f}% "
            f"mission use and still finish above the {low_threshold:.1f}% low-battery "
            "failsafe threshold; the simulated flight did not take off",
        )
        return result("no_go_battery", flight_go=False, landed_at="launch", drone_home=True)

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
        if failsafe_action == "land":
            add_event(
                "failsafe",
                "failsafe_land",
                f"{reason}; the plan failsafe action is auto-land at the current position",
            )
            return land_now("land", altitude_m, position, "failsafe_landed", "auto-land finished")
        needed = _failsafe_return_energy(
            plan, wind_mps, position=position, altitude_m=altitude_m
        )
        if battery - needed >= reserve - 1e-9:
            clock += _failsafe_return_time(plan, wind_mps, position)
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
        add_event(
            "failsafe",
            "failsafe_land",
            f"{reason}; auto-return would leave {round(battery - needed, 1):.1f}% "
            f"battery, below the {reserve:.1f}% reserve, so the simulation auto-lands "
            "at the current position",
        )
        return land_now("land", altitude_m, position, "failsafe_landed", "auto-land finished")

    def fault_at(
        phase: str, position: str, altitude_m: float
    ) -> Optional[Dict[str, Any]]:
        nonlocal clock, battery, gps_ok
        if fault == "none" or fault_phase != phase:
            return None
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

    # Outbound cruise to the site.
    mode = nav_for("outbound", cruise_alt, distance)
    if not mode:
        return no_nav("outbound", cruise_alt, "home_air")
    battery -= _cruise_energy(distance, wind_mps)
    clock += _cruise_time(distance, speed, wind_mps)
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
    battery -= _cruise_energy(distance, wind_mps)
    clock += _cruise_time(distance, speed, wind_mps)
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
        return {"version": SCHEMA_VERSION, "plans": [], "runs": [], "checkins": []}

    def _load(self) -> Dict[str, Any]:
        state = load_strict_state(
            self.root,
            STATE_FILENAME,
            version=SCHEMA_VERSION,
            error_cls=DroneRepeaterError,
            make_default=self._default,
        )
        return {
            "version": SCHEMA_VERSION,
            "plans": rows(state, "plans"),
            "runs": rows(state, "runs"),
            "checkins": rows(state, "checkins"),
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

    # -- plans -----------------------------------------------------------
    def plan_set(
        self,
        site_label: Any,
        *,
        structure: Any = "tree",
        mount_height_m: Any = DEFAULT_MOUNT_HEIGHT_M,
        distance_m: Any = DEFAULT_DISTANCE_M,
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
        clean_note = reject_contact_text(
            note, "note", DroneRepeaterError, limit=MAX_NOTE
        )

        warnings = self._nav_warnings(
            cruise, fallbacks, distance, clean_landmarks, clean_relays
        )
        state = self._load()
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
            "gps_primary": True,
            "gps_only_navigation": False,
            "note": clean_note,
            "active": True,
            "superseded_at": "",
            "created_at": self._now(),
        }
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
    ) -> Tuple[float, float, float, str, str]:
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
        battery = round(
            _number(battery_pct, "battery", minimum=0.0, maximum=100.0), 1
        )
        clean_fault = _choice(fault, "fault", FAULTS)
        clean_phase = _choice(fault_phase, "fault phase", FAULT_PHASES)
        return wind, gust, battery, clean_fault, clean_phase

    def simulate(
        self,
        *,
        wind_mps: Any = DEFAULT_SIM_WIND_MPS,
        gust_mps: Any = "",
        battery_pct: Any = DEFAULT_SIM_BATTERY_PCT,
        fault: Any = "none",
        fault_phase: Any = "outbound",
    ) -> Dict[str, Any]:
        wind, gust, battery, clean_fault, clean_phase = self._parsed_flight_inputs(
            wind_mps=wind_mps,
            gust_mps=gust_mps,
            battery_pct=battery_pct,
            fault=fault,
            fault_phase=fault_phase,
        )
        state = self._load()
        plan = dict(self._require_plan(state))
        fallbacks = _fallbacks(plan.get("nav_fallbacks"))
        plan["nav_fallbacks"] = fallbacks
        if len(state["runs"]) >= MAX_RUNS:
            raise DroneRepeaterRefused("run history is full; no runs were deleted")
        flight = _run_flight(
            plan,
            "deploy",
            wind_mps=wind,
            gust_mps=gust,
            battery_pct=battery,
            fault=clean_fault,
            fault_phase=clean_phase,
        )
        run = {
            "id": new_id("run", [item.get("id") for item in state["runs"]]),
            "kind": "deploy",
            "plan_id": plan.get("id", ""),
            "site_label": plan.get("site_label", ""),
            "radio": plan.get("radio", ""),
            "structure": plan.get("structure", ""),
            "wind_mps": wind,
            "gust_mps": gust,
            "battery_start_pct": battery,
            "fault": clean_fault,
            "fault_phase": clean_phase,
            "simulated": True,
            "real_drone_flown": False,
            "real_radio_used": False,
            "plan": plan,
            **flight,
            "created_at": self._now(),
        }
        state["runs"].append(run)
        self._save(state)
        if run["outcome"] in ("no_go_wind", "no_go_battery", "failsafe_landed"):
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
        target["last_checkin_at"] = row["at"]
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
            for key in ("landmarks", "mesh_relays"):
                number = finite_number(plan.get(key), key, error_cls=ValueError)
                if number < 0 or not number.is_integer():
                    raise ValueError(key)
                plan[key] = int(number)
        except (DroneRepeaterError, TypeError, ValueError, OverflowError):
            raise DroneRepeaterError(malformed) from None
        return plan

    def retrieve(
        self,
        *,
        run_id: Any = "",
        wind_mps: Any = DEFAULT_SIM_WIND_MPS,
        gust_mps: Any = "",
        battery_pct: Any = DEFAULT_SIM_BATTERY_PCT,
        fault: Any = "none",
        fault_phase: Any = "outbound",
    ) -> Dict[str, Any]:
        wind, gust, battery, clean_fault, clean_phase = self._parsed_flight_inputs(
            wind_mps=wind_mps,
            gust_mps=gust_mps,
            battery_pct=battery_pct,
            fault=fault,
            fault_phase=fault_phase,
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
        flight = _run_flight(
            plan,
            "retrieval",
            wind_mps=wind,
            gust_mps=gust,
            battery_pct=battery,
            fault=clean_fault,
            fault_phase=clean_phase,
        )
        run = {
            "id": new_id("run", [item.get("id") for item in state["runs"]]),
            "kind": "retrieval",
            "plan_id": plan.get("id", ""),
            "deploy_run_id": target.get("id", ""),
            "site_label": plan.get("site_label", ""),
            "radio": plan.get("radio", ""),
            "structure": plan.get("structure", ""),
            "wind_mps": wind,
            "gust_mps": gust,
            "battery_start_pct": battery,
            "fault": clean_fault,
            "fault_phase": clean_phase,
            "simulated": True,
            "real_drone_flown": False,
            "real_radio_used": False,
            "plan": plan,
            **flight,
            "created_at": self._now(),
        }
        run["node_returned"] = bool(
            run.get("picked_up")
            and run.get("outcome") in ("retrieved", "failsafe_returned")
        )
        run["warnings"] = warnings + list(run.get("warnings") or [])
        if run["node_returned"]:
            target["node_status"] = "retrieved"
            target["retrieved_at"] = self._now()
            target["retrieval_run_id"] = run["id"]
        elif run.get("picked_up") and run.get("outcome") == "failsafe_landed":
            # The node left the site with the drone, but did not come home.  Do
            # not leave it looking like it still waits on the treetop.
            target["node_status"] = "with_landed_drone"
            target["landed_drone_run_id"] = run["id"]
        state["runs"].append(run)
        self._save(state)
        if run["outcome"] in ("no_go_wind", "no_go_battery", "failsafe_landed"):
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
            "simulation_only": True,
            "real_drone_flown": False,
            "warnings": run["warnings"],
            "message": self._run_message(run),
            "limits": LIMITS,
            "privacy_note": PRIVACY_NOTE,
            "safety": self.safety(),
        }

    # -- read-only views -------------------------------------------------
    def list_runs(self, *, limit: Any = 50) -> List[Dict[str, Any]]:
        count = _integer(limit, "limit", minimum=1, maximum=200)
        state = self._load()
        return [dict(row) for row in state["runs"][-count:]][::-1]

    def status(self) -> Dict[str, Any]:
        state = self._load()
        plan = self._current_plan(state)
        runs = state["runs"]
        pending = [
            row
            for row in runs
            if row.get("kind") == "deploy"
            and row.get("released") is True
            and row.get("node_status") in ("deployed", "checked_in", "checkin_missed")
        ]
        pending_nodes = [
            {
                "run_id": row.get("id", ""),
                "site_label": row.get("site_label", ""),
                "radio": row.get("radio", ""),
                "node_status": row.get("node_status", ""),
                "deployed_at": row.get("created_at", ""),
            }
            for row in pending
        ]
        landed_drone = [
            row
            for row in runs
            if row.get("kind") == "deploy"
            and row.get("node_status") == "with_landed_drone"
        ]
        hidden_plans = sum(1 for row in state["plans"] if row.get("active") is not True)
        return {
            "ok": True,
            "plan": self._with_flags(plan) if plan is not None else None,
            "plan_visible": plan is not None,
            "plan_count": len(state["plans"]),
            "hidden_plan_count": hidden_plans,
            "run_count": len(runs),
            "checkin_count": len(state["checkins"]),
            "pending_node_count": len(pending),
            "pending_nodes": pending_nodes,
            "landed_drone_node_count": len(landed_drone),
            "latest_run": dict(runs[-1]) if runs else None,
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
        for row in data.get("pending_nodes") or []:
            lines.append(
                f"  node {row.get('run_id')}  site={row.get('site_label')}  "
                f"radio={row.get('radio')}  status={row.get('node_status')}"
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
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "plan-set",
            "plan-list",
            "simulate",
            "checkin",
            "retrieve",
            "runs",
            "status",
            "safety",
            "sources",
        ],
        help="plan-set, plan-list, simulate, checkin, retrieve, runs, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="plan-set: site label")
    parser.add_argument("--structure", default="tree", help="plan-set: tree or mast")
    parser.add_argument("--mount-height-m", dest="mount_height_m", default="12", help="plan-set: tree top or mast height in metres")
    parser.add_argument("--distance-m", dest="distance_m", default="300", help="plan-set: horizontal distance from launch in metres")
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
    parser.add_argument("--wind-mps", dest="wind_mps", default="3", help="simulate or retrieve: sustained wind in metres per second")
    parser.add_argument("--gust-mps", dest="gust_mps", default="", help="simulate or retrieve: gust in metres per second (default wind plus 2)")
    parser.add_argument("--battery-pct", dest="battery_pct", default="80", help="simulate or retrieve: starting battery percent")
    parser.add_argument("--fault", default="none", help="simulate or retrieve: none, link-loss, low-battery, gps-loss or gust")
    parser.add_argument("--fault-phase", dest="fault_phase", default="outbound", help="simulate or retrieve: outbound, site or return")
    parser.add_argument("--heard", default="yes", help="checkin: heard over the simulated mesh, yes or no")
    parser.add_argument("--hops", default="1", help="checkin: simulated mesh hops (1 to 8)")
    parser.add_argument("--run", default="", help="checkin or retrieve: deployment run id (default latest)")
    parser.add_argument("--note", default="", help="plan-set or checkin: short note")
    parser.add_argument("--limit", default="50", help="runs: number of rows (1 to 200)")
    parser.add_argument("--all", dest="include_all", action="store_true", help="plan-list: include superseded plans")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_events(run: Mapping[str, Any]) -> None:
    for event in run.get("events") or []:
        detail = f"  {event.get('detail')}" if event.get("detail") else ""
        print(f"  t={event.get('t')}s  {event.get('phase')}  {event.get('event')}{detail}")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    as_json = bool(getattr(args, "json", False))
    action = getattr(args, "action", "status") or "status"
    value = str(getattr(args, "value", "") or "").strip()
    sim = DroneRepeaterSimulator(workspace)
    try:
        if action == "plan-set":
            result = sim.plan_set(
                value,
                structure=getattr(args, "structure", "tree"),
                mount_height_m=getattr(args, "mount_height_m", "12"),
                distance_m=getattr(args, "distance_m", "300"),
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
                wind_mps=getattr(args, "wind_mps", "3"),
                gust_mps=getattr(args, "gust_mps", ""),
                battery_pct=getattr(args, "battery_pct", "80"),
                fault=getattr(args, "fault", "none"),
                fault_phase=getattr(args, "fault_phase", "outbound"),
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
                wind_mps=getattr(args, "wind_mps", "3"),
                gust_mps=getattr(args, "gust_mps", ""),
                battery_pct=getattr(args, "battery_pct", "80"),
                fault=getattr(args, "fault", "none"),
                fault_phase=getattr(args, "fault_phase", "outbound"),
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
    "LIMITS",
    "NAV_FALLBACKS",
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
