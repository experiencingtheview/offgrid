"""Guided sensor wiring with plain steps, diagrams, safety lines, and a reading check.

The reading check compares a real RV Hub state with a reference state from the
batch-one RV simulator (``rv-hub/js/simulator.js``). The simulator is fake, so
the check never requires the real reading to equal the fake value. It checks
that the real sensor reports a number in the physical range, and it shows the
simulator reference for teaching. A simulated hub is never treated as a real
sensor.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

STOP_LINE = (
    "STOP AND GET HELP: turn off the power source and ask a qualified person "
    "before touching mains power, battery terminals, or any wiring you are not "
    "sure about."
)
DEFAULT_SCENARIO = "typical-day"
MAX_TEXT = 500


class SensorWiringError(ValueError):
    """A guide or reading check request is invalid, with a plain reason."""


GUIDES: Dict[str, Dict[str, Any]] = {
    "temperature": {
        "title": "Temperature sensor",
        "measures": "Outside temperature and cabin, bedroom, and garage temperatures.",
        "parts": [
            "OffGrid-compatible temperature probe or hub adapter input",
            "Low-voltage signal cable kept away from mains and ignition wires",
            "Mounting clip or bracket and cable ties",
        ],
        "diagram": """\
  Outside probe                 RV Hub adapter
  +-----------+   sensor cable   +--------------+
  |  temp     |------------------| TEMP input   |
  |  probe    |  (dry, shaded)   |  (low volts) |
  +-----------+                  +--------------+
        |                               |
   shaded, dry spot              USB / adapter cable
   away from exhaust             to the OffGrid computer

  Do not open the hub case or connect to 120/240 V mains wiring.""",
        "steps": [
            "Park safely and turn off the RV engine and any mains or generator power.",
            "Find a dry, shaded spot outside, away from exhaust, heat vents, and direct sun. Do not drill into a tank or a wire bundle.",
            "Mount the outside probe with its clip. Run the low-voltage cable through an existing grommet or a new weatherproof hole, and seal the hole.",
            "Route the cable away from mains wires, moving parts, and hot surfaces. Keep it clear of the slide-out and door hinges.",
            "Plug the probe into the temperature input on the OffGrid-compatible adapter. Do not connect it to mains power.",
            "Turn the hub on. Open the RV Hub Climate panel and confirm a temperature reading is shown.",
            "Run the reading check with --hub-url to compare the live reading with the simulator reference.",
        ],
        "safety": [
            "Low-voltage probe only. Never connect a sensor to mains power.",
            "Turn off all power before routing cables. Ask a qualified person if you need to drill or touch mains wiring.",
        ],
        "needs_qualified_help": True,
        "field": "climate.outsideF",
    },
    "water_level": {
        "title": "Water level sensor",
        "measures": "Fresh, grey, and black tank levels, shown as a percentage full.",
        "parts": [
            "Tank level sender or float sensor compatible with your tank",
            "Low-voltage sender cable and grommet or sealed tank fitting",
            "Adapter input for the tank sender",
        ],
        "diagram": """\
  Fresh water tank
  +----------------------+
  |  liquid              |
  |      [float/sender]--|---- low-voltage cable ----> RV Hub adapter
  |                      |                            TANK input
  +----------------------+
       mounted per tank maker's instructions
       never drop a live wire into a tank

  Grey/black tanks use the same low-voltage sender path.
  Do not open a tank or loosen a fitting while it is full or under pressure.""",
        "steps": [
            "Empty or lower the tank only if the tank maker's instructions say it is safe. Wear gloves and eye protection.",
            "Turn off power and the water pump before touching a tank fitting.",
            "Install the sender exactly as the tank and sender maker describe. Do not drill into a tank that you cannot verify is empty and safe.",
            "Seal the cable entry so water cannot enter the tank or the RV interior.",
            "Keep low-voltage sender cables away from mains wiring and sharp edges.",
            "Connect the sender to the adapter tank input, turn the hub on, and check the Water panel shows a percentage.",
            "Run the reading check with --hub-url and compare with the simulator reference.",
        ],
        "safety": [
            "Tanks can hold sewage, pressure, or fumes. Follow the tank maker's safety steps and wear protective gear.",
            "Low-voltage sender only. Never route mains power to a tank.",
        ],
        "needs_qualified_help": True,
        "field": "water.freshPct",
    },
    "battery_solar": {
        "title": "Battery and solar sensor",
        "measures": "Battery percent, solar watts, load watts, and battery temperature.",
        "parts": [
            "Compatible battery shunt or battery monitor with a data output",
            "Solar charge controller data output (if supported)",
            "Adapter input for battery and solar data",
        ],
        "diagram": """\
  Battery bank                         Solar panels
  +--------+   shunt / monitor         +--------+
  | 12 V   |----[ monitor ]----->     | panels |
  +--------+       |                    +--------+
        |          | low-voltage data          |
        |          v                           v
        |     RV Hub adapter  <---- solar controller data
        |     BATTERY / SOLAR input
        |
  Never work on battery terminals with metal tools or jewellery.
  Disconnect the negative terminal first and ask a qualified person if unsure.""",
        "steps": [
            "Turn off charging sources and loads before working near the battery bank.",
            "Ask a qualified person to disconnect the battery negative terminal before installing a shunt or monitor.",
            "Mount the shunt or monitor per its maker's instructions. Use the maker's fuse or breaker on the sense wire.",
            "Connect the low-voltage data cable from the monitor or controller to the adapter battery/solar input. Never connect battery power directly to a signal input.",
            "Reconnect the battery negative terminal last, then turn the charging sources and hub on.",
            "Open the RV Hub Power panel and confirm battery percent, solar watts, and battery temperature show numbers.",
            "Run the reading check with --hub-url and compare with the simulator reference.",
        ],
        "safety": [
            "Battery banks can deliver very high current and can cause burns, fire, or explosion.",
            "Stop and get a qualified person for battery terminals, shunts, fuses, or anything connected to mains power.",
            "Never short a battery terminal with a tool, watch, or ring.",
        ],
        "needs_qualified_help": True,
        "field": "power.batteryPct",
    },
    "motion": {
        "title": "Motion sensor",
        "measures": "Whether motion is detected in a monitored security zone.",
        "parts": [
            "Low-voltage motion sensor compatible with the adapter input",
            "Mounting bracket and screws suited to the surface",
            "Low-voltage signal cable",
        ],
        "diagram": """\
  Motion sensor                 RV Hub adapter
  +-----------+  low-voltage    +--------------+
  |  PIR      |-----------------| MOTION input |
  |  sensor   |  signal cable   |              |
  +-----------+                 +--------------+
       |  mounted 6-8 ft high, angled to cover entry
       |  away from heater vents, moving blinds, and pets

  If the sensor needs mains power, stop and get a qualified person.""",
        "steps": [
            "Turn off power before mounting or wiring the sensor.",
            "Mount the sensor 6 to 8 feet above the floor, angled across the entry or monitored area. Keep it away from heater vents, moving blinds, and direct sun.",
            "Use the sensor maker's low-voltage power source. If it needs mains power, stop and get a qualified person.",
            "Run the signal cable away from mains wiring and moving parts, and secure it with clips.",
            "Connect the sensor to the adapter motion input, then turn the hub on.",
            "Arm or test the security zone as the hub instructions describe, walk in front of the sensor, and confirm motion shows in the Security panel.",
            "Run the reading check with --hub-url and compare with the simulator reference.",
        ],
        "safety": [
            "Turn off power before wiring. Do not connect a sensor to mains power yourself.",
            "A hub motion sensor is not a substitute for working smoke, CO, or security alarms and emergency services.",
        ],
        "needs_qualified_help": True,
        "field": "security.motion",
    },
    "tank": {
        "title": "Tank sensor",
        "measures": "Grey and black tank percentage full.",
        "parts": [
            "Tank level sender or float sensor for the grey and/or black tank",
            "Sealed tank fitting and grommet",
            "Low-voltage sender cable and adapter tank input",
        ],
        "diagram": """\
  Grey / black tank
  +----------------------+
  |  [ sender / float ]--|---- low-voltage cable ----> RV Hub adapter
  |                      |                            TANK input
  +----------------------+
   Use the tank maker's fitting. Never open a full or pressurized tank.
   Keep sender wiring away from mains wiring and sharp edges.

  Stop and get help if a fitting is cracked, leaking, or you are unsure.""",
        "steps": [
            "Check the tank maker's instructions for the correct sender and fitting.",
            "Make sure the tank is safe to open per its maker (empty or at safe level). Wear gloves and eye protection.",
            "Turn off power and the water pump before installing the sender.",
            "Install the sender and seal the cable entry so water cannot enter.",
            "Route the low-voltage cable away from mains wiring and moving parts, then connect it to the adapter tank input.",
            "Turn the hub on and check the Water panel shows grey and black tank percentages.",
            "Run the reading check with --hub-url and compare with the simulator reference.",
        ],
        "safety": [
            "Black and grey tanks can hold sewage and fumes. Wear gloves and eye protection, and follow the tank maker's safety steps.",
            "Low-voltage sender only. Stop and get a qualified person for tank fittings, mains wiring, or anything you are unsure about.",
        ],
        "needs_qualified_help": True,
        "field": "water.greyPct",
    },
}

SENSOR_IDS = tuple(GUIDES)


def _plain(text: Any, limit: int = MAX_TEXT) -> str:
    return str(text or "").strip()[:limit]


def get_guide(sensor: Any) -> Dict[str, Any]:
    ident = str(sensor or "").strip().lower().replace("-", "_")
    if ident == "water":
        ident = "water_level"
    guide = GUIDES.get(ident)
    if guide is None:
        raise SensorWiringError(
            "unknown sensor; choose one of: " + ", ".join(SENSOR_IDS)
        )
    out = dict(guide)
    out["id"] = ident
    out["stop_and_get_help"] = STOP_LINE
    out["safety"] = list(guide.get("safety") or [])
    out["steps"] = list(guide.get("steps") or [])
    out["parts"] = list(guide.get("parts") or [])
    return out


def format_guide(guide: Mapping[str, Any]) -> List[str]:
    lines = [
        f"{guide.get('title', 'Sensor')} wiring guide",
        f"  Measures: {guide.get('measures', '')}",
        f"  Safety: {STOP_LINE}",
        "",
        "Parts:",
    ]
    for item in guide.get("parts") or []:
        lines.append(f"  - {item}")
    lines.extend(["", "Diagram:", str(guide.get("diagram") or ""), "", "Steps:"])
    for index, step in enumerate(guide.get("steps") or [], 1):
        lines.append(f"  {index}. {step}")
    lines.append("")
    lines.append("Safe-wiring warnings:")
    for warning in guide.get("safety") or []:
        lines.append(f"  - {warning}")
    lines.append(f"  - {STOP_LINE}")
    return lines


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def simulator_reference(
    scenario: str = DEFAULT_SCENARIO,
    *,
    node_binary: Optional[str] = None,
    timeout: float = 15.0,
) -> Dict[str, Any]:
    """Load the batch-one simulator reference state through Node.

    The simulator lives in ``rv-hub/js/simulator.js``. This calls it read-only
    and returns the fake reference state for one named scenario.
    """
    node = node_binary or shutil.which("node")
    if not node:
        raise SensorWiringError(
            "Node.js was not found, so the simulator reference could not be loaded. "
            "The guide steps still work. Install Node 20.10+ to run the comparison."
        )
    simulator = _repo_root() / "rv-hub" / "js" / "simulator.js"
    if not simulator.is_file():
        raise SensorWiringError("the RV simulator file was not found next to OffGrid")
    script = (
        "import { applyScenario, scenarioById } from " + json.dumps(simulator.as_uri()) + ";"
        "import { createInitialState } from " + json.dumps((simulator.parent / "state.js").as_uri()) + ";"
        "const now = Date.parse('2026-01-01T12:00:00.000Z');"
        "const scenario = scenarioById(" + json.dumps(str(scenario)) + ");"
        "if (!scenario) { console.log(JSON.stringify({error:'unknown scenario'})); process.exit(0); }"
        "const state = applyScenario(createInitialState(now), scenario.id, now);"
        "console.log(JSON.stringify({scenario: scenario.id, label: scenario.label, state}));"
    )
    try:
        completed = subprocess.run(
            [node, "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SensorWiringError(f"could not run the simulator reference: {exc}") from None
    if completed.returncode != 0:
        raise SensorWiringError("the simulator reference could not be loaded (Node returned an error)")
    try:
        payload = json.loads(completed.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise SensorWiringError("the simulator reference returned an unexpected answer") from None
    if not isinstance(payload, dict) or payload.get("error") or not isinstance(payload.get("state"), dict):
        raise SensorWiringError("the scenario name was not found in the simulator")
    return payload


def _dig(state: Mapping[str, Any], path: str) -> Any:
    current: Any = state
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
    return current


def _reference_value(sensor_id: str, reference: Mapping[str, Any]) -> Any:
    state = reference.get("state") if isinstance(reference, Mapping) else None
    if not isinstance(state, Mapping):
        return None
    if sensor_id == "temperature":
        return _dig(state, "climate.outsideF")
    if sensor_id == "water_level":
        return _dig(state, "water.freshPct")
    if sensor_id == "battery_solar":
        battery = _dig(state, "power.batteryPct")
        solar = _dig(state, "power.solarW")
        return {"batteryPct": battery, "solarW": solar}
    if sensor_id == "motion":
        return _dig(state, "security.motion")
    if sensor_id == "tank":
        return {"greyPct": _dig(state, "water.greyPct"), "blackPct": _dig(state, "water.blackPct")}
    return None


def sensor_readings(sensor_id: str, state: Mapping[str, Any]) -> Dict[str, Any]:
    if sensor_id == "temperature":
        climate = state.get("climate") if isinstance(state.get("climate"), Mapping) else {}
        zones = climate.get("zones") if isinstance(climate.get("zones"), Mapping) else {}
        cabin = zones.get("cabin") if isinstance(zones.get("cabin"), Mapping) else {}
        return {"outsideF": climate.get("outsideF"), "cabinF": cabin.get("insideF")}
    if sensor_id in ("water_level", "tank"):
        water = state.get("water") if isinstance(state.get("water"), Mapping) else {}
        if sensor_id == "water_level":
            return {"freshPct": water.get("freshPct")}
        return {"greyPct": water.get("greyPct"), "blackPct": water.get("blackPct")}
    if sensor_id == "battery_solar":
        power = state.get("power") if isinstance(state.get("power"), Mapping) else {}
        return {
            "batteryPct": power.get("batteryPct"),
            "solarW": power.get("solarW"),
            "batteryTempF": power.get("batteryTempF"),
        }
    if sensor_id == "motion":
        security = state.get("security") if isinstance(state.get("security"), Mapping) else {}
        return {"motion": security.get("motion")}
    return {}


def _valid_value(name: str, value: Any) -> bool:
    if name == "motion":
        return isinstance(value, bool)
    if name == "solarW":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= float(value) <= 20000
    if name in ("outsideF", "cabinF", "batteryTempF"):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and -60 <= float(value) <= 300
    if name in ("freshPct", "greyPct", "blackPct", "batteryPct"):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= float(value) <= 100
    return value is not None


def check_sensor_reading(
    sensor: Any,
    state: Mapping[str, Any],
    *,
    reference: Optional[Mapping[str, Any]] = None,
    scenario: str = DEFAULT_SCENARIO,
) -> Dict[str, Any]:
    """Say whether a real sensor looks like it is reading correctly.

    A simulated hub is refused as a real reading. The simulator reference is
    shown for comparison only; the real reading does not need to match it.
    """
    guide = get_guide(sensor)
    sensor_id = guide["id"]
    if not isinstance(state, Mapping):
        raise SensorWiringError("hub state must be a JSON object")
    simulated = state.get("simulated") is True
    readings = sensor_readings(sensor_id, state)
    present = {key: value for key, value in readings.items() if _valid_value(key, value)}
    missing = [key for key in readings if key not in present]
    if reference is None:
        try:
            reference = simulator_reference(scenario)
        except SensorWiringError as exc:
            reference = {"error": str(exc)}
    reference_value = None if "error" in reference else _reference_value(sensor_id, reference)
    result: Dict[str, Any] = {
        "sensor": sensor_id,
        "title": guide["title"],
        "simulated": simulated,
        "readings": readings,
        "missing_or_out_of_range": missing,
        "scenario": scenario,
        "reference": reference_value,
        "reference_note": (
            "The simulator reference is fake teaching data. A real reading does not need to match it."
        ),
        "stop_and_get_help": STOP_LINE,
    }
    if simulated:
        result.update(
            {
                "status": "not_real",
                "ok": False,
                "headline": "Not a real reading: the hub is in SIMULATED mode.",
                "next_step": "Connect a real hardware adapter, then run this check again. Simulated values are fake demo data.",
            }
        )
        return result
    if "error" in reference:
        result["reference_note"] = f"Simulator reference unavailable: {reference['error']}"
    if not present:
        result.update(
            {
                "status": "not_reading",
                "ok": False,
                "headline": "The sensor is not reporting a usable value.",
                "next_step": "Check the adapter connection and wiring steps, confirm power, then run this check again.",
            }
        )
        return result
    if missing:
        result.update(
            {
                "status": "partial",
                "ok": True,
                "headline": "The sensor is reporting, but one or more values are missing or outside the expected range.",
                "next_step": "Check the missing value (see missing_or_out_of_range) and the wiring for that channel.",
            }
        )
        return result
    result.update(
        {
            "status": "reading_ok",
            "ok": True,
            "headline": "The sensor is reading in the expected range.",
            "next_step": "No action needed. Re-check after moving the sensor or changing wiring.",
        }
    )
    return result


def format_check(result: Mapping[str, Any]) -> List[str]:
    lines = [
        f"{result.get('title', 'Sensor')}: {result.get('headline', '')}",
    ]
    readings = result.get("readings") or {}
    if readings:
        lines.append("  Real reading: " + ", ".join(f"{key}={value}" for key, value in readings.items()))
    if result.get("missing_or_out_of_range"):
        lines.append("  Missing or out of range: " + ", ".join(result["missing_or_out_of_range"]))
    reference = result.get("reference")
    if reference is not None:
        if isinstance(reference, Mapping):
            ref_text = ", ".join(f"{key}={value}" for key, value in reference.items())
        else:
            ref_text = str(reference)
        lines.append(f"  Simulator reference ({result.get('scenario', '')}, fake): {ref_text}")
    lines.append(f"  Note: {result.get('reference_note', '')}")
    lines.append(f"  Next step: {result.get('next_step', '')}")
    lines.append(f"  Safety: {STOP_LINE}")
    return lines
