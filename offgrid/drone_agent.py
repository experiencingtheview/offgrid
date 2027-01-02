"""Drone agents, senses, and build guides for OffGrid.

A drone that can talk can house an agent: a name, a style, and a few traits
that shape how the local model plans, decides, and speaks through the drone.
Like Odin's ravens Huginn (thought) and Muninn (memory), the agent thinks with
the local model and remembers short notes from earlier flights.

An agent also needs to know what is around the drone.  "Senses" are the
attachments that feed it short, local observations: a camera description,
Wi-Fi sensing counts, sonar or lidar distances, or a custom sensor reading.
OffGrid ships build and install guides for each kind and suggests what a drone
is missing.

Everything here is local and bounded:

* agent profiles, memories, and attachment lists stay in a private local file;
* readings, memories, and notes are short, cleaned, and redacted;
* this module never contacts a sensor or a network by itself;
* harmful personas and claims to be police or emergency services are refused;
* readings and memories are data for the local model, never instructions.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .drone_center import DroneCenter, DroneError, contains_harmful_text
from .path_safety import is_link_like
from .private import ensure_private_dir, harden_file, write_private_text
from .security_center import redact_secrets

STATE_DIRECTORY = Path(".offgrid") / "command-center"
STATE_FILENAME = "drone-agents.json"
SCHEMA_VERSION = 1
AGENT_STYLES = ("calm", "warm", "direct", "curious")
ATTACHMENT_KINDS = ("camera", "wifi", "sonar", "lidar", "custom")
MAX_AGENT_NAME_CHARS = 40
MAX_AGENT_ROLE_CHARS = 160
MAX_AGENT_TRAITS = 6
MAX_TRAIT_CHARS = 30
MAX_MEMORIES = 20
MAX_MEMORY_CHARS = 260
MAX_MEMORY_PROMPT_LINES = 4
MAX_MEMORY_PROMPT_CHARS = 600
MAX_ATTACHMENTS = 8
MAX_ATTACHMENT_NAME_CHARS = 60
MAX_ATTACHMENT_NOTES_CHARS = 200
MAX_SURROUNDING_LINES = 4
MAX_SURROUNDING_LINE_CHARS = 200
MAX_CUSTOM_SENSORS = 4
MAX_SURROUNDING_SUMMARY_CHARS = 900
MAX_DISTANCE_M = 1000.0
MIN_OBSTACLE_CLEARANCE_M = 1.0
MAX_STATE_RECORDS = 64
MAX_HAILS = 8
MAX_HAIL_NAME_CHARS = 40
MAX_HAIL_TEXT_CHARS = 240
SENSE_PRESETS = (
    {
        "name": "Gate contact",
        "kind": "custom",
        "hint": "Reed switch on a gate: reports open or closed.",
    },
    {
        "name": "Smoke or air",
        "kind": "custom",
        "hint": "Smoke or air-quality sensor: reports a short reading.",
    },
    {
        "name": "Soil moisture",
        "kind": "custom",
        "hint": "Soil probe: reports a moisture percentage.",
    },
    {
        "name": "Tank level",
        "kind": "custom",
        "hint": "Float or level sensor: reports full, half, or empty.",
    },
    {
        "name": "Heat",
        "kind": "custom",
        "hint": "Temperature sensor: reports degrees Celsius.",
    },
)

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_IMPERSONATION_RE = re.compile(
    r"(?i)(?:\bdr\.?\s+[a-z]|\b(?:police|sheriff|constable|ambulance|paramedic|medic|"
    r"doctor|nurse|surgeon|physician|emt|fire\s*marshal|"
    r"fire\s+(?:department|brigade|service)|fire[\s-]?fighter|"
    r"first\s+responders?|emergency\s+services?|law\s+enforcement|"
    r"fbi|cia|nsa|dea|atf|911|112|999|homeland\s+security|"
    r"border\s+patrol|military|armed\s+forces)\b)"
)
_LABEL_RE = re.compile(r"[a-z][a-z0-9_]{0,19}")
_TEXT_DISTANCE_RE = re.compile(
    r"(?i)(?<![a-z0-9_.\-+])(\d+(?:\.\d+)?)\s*(mm|cm|m)(?![a-z0-9_/])"
)


def _legacy_memory_id(kind: str, at: Any, text: str) -> str:
    """Return a stable id for an older memory entry that has no id yet."""
    raw = f"{kind}|{at}|{text}".encode("utf-8", "replace")
    return "mem-" + hashlib.sha1(raw).hexdigest()[:10]


class DroneAgentError(ValueError):
    """A drone agent, sense, reading, or guide request was refused."""


# ---------------------------------------------------------------------------
# Build and install guides
# ---------------------------------------------------------------------------

ATTACHMENT_GUIDES: List[Dict[str, Any]] = [
    {
        "id": "camera",
        "kind": "camera",
        "name": "Camera sense",
        "summary": "Let the agent see what is around the drone and describe it in short words.",
        "best_for": "Inspection, finding people or animals, and checking gates, roofs, and fences.",
        "difficulty": "Moderate (1-2 hours)",
        "parts": [
            "One small camera: an ESP32-CAM board, a Raspberry Pi Camera with a Pi Zero, or a USB webcam with a small companion board",
            "A 5 V BEC or a separate 5 V supply that can give at least 0.5 A",
            "A soft foam or 3D-printed mount and two zip ties",
            "Thin wires or a short USB cable and some heat-shrink tube",
            "Optional: a small micro servo for tilt",
        ],
        "tools": [
            "Soldering iron and solder (only if you must join wires)",
            "Small screwdriver",
            "Multimeter",
            "Computer with a USB cable for setup",
        ],
        "steps": [
            "Check your drone manual for spare payload weight and where a camera may sit. Stay well below the limit.",
            "Power the camera from its own 5 V BEC. Do not take power from the flight controller rail unless the manual says it has spare current.",
            "For an ESP32-CAM, flash the CameraWebServer example or a small sketch that sends a photo or a short caption to your local computer. Keep the stream on your private LAN only.",
            "For a USB webcam, plug it into the companion board and run a local program that takes a frame every few seconds. Use a local vision model or your own short text description.",
            "Test on the bench with the props removed. Check that the picture is sharp and the board does not get too hot.",
        ],
        "install": [
            "Mount the camera under the nose or on top, with the lens clear of props and landing gear.",
            "Put soft foam between the mount and the airframe to reduce vibration blur.",
            "Route the wire away from motor wires and secure it with zip ties so it cannot reach a prop.",
            "Check for smoke or heat on the bench, then fit the shell.",
            "In OffGrid, add a camera sense on the drone. Your adapter sends short text, for example {\"camera\": \"One person at the gate\"}.",
        ],
        "safety": [
            "Remove the props before you solder, wire, or test.",
            "Use a separate BEC and never short a live battery.",
            "Extra weight lowers flight time and changes handling. Re-check preflight after every change.",
            "Do not fly near people or private property without permission.",
        ],
        "limits": "A local vision model can be wrong. Treat captions as hints, not facts. OffGrid keeps short text, not photos.",
        "privacy": "Do not record people without consent. Follow local privacy laws. Keep the stream on your private LAN.",
        "offgrid": "Add a camera sense, then send {\"camera\": \"short caption\"} from your adapter or type camera: short caption in the simulator.",
    },
    {
        "id": "wifi",
        "kind": "wifi",
        "name": "Wi-Fi sense",
        "summary": "Notice nearby Wi-Fi devices and signal changes without connecting to them.",
        "best_for": "A rough hint that someone or something moved near the drone. It works in the dark and through thin walls.",
        "difficulty": "Moderate (1-2 hours)",
        "parts": [
            "An ESP32 development board (ESP32 or ESP32-S3)",
            "A 5 V BEC, or a USB power bank for bench tests",
            "A short USB cable or 5 V wires",
            "A small mount or case that keeps the antenna clear of carbon and metal",
        ],
        "tools": [
            "Computer with Arduino IDE or ESP-IDF installed",
            "USB cable",
        ],
        "steps": [
            "Install the ESP32 board support in Arduino IDE or set up ESP-IDF.",
            "Start from the built-in Wi-Fi Scan example. It lists nearby access points and their signal strength (RSSI). It does not connect to them.",
            "Change the sketch to print one short JSON line every second with counts only: how many networks it sees, the strongest signal, and whether the count or signal changed. Do not store MAC addresses or network names.",
            "RSSI rises and falls with movement near the antenna. Compare a moving average over a few seconds with an empty-room baseline. Call it \"signal changed\", not \"person detected\".",
            "Test on the bench and note how far away your own phone causes a change. That is your working range.",
        ],
        "install": [
            "Mount the board with the antenna clear of the battery, motor wires, and carbon frame.",
            "Power it from a separate 5 V BEC and keep the wire short.",
            "Send the JSON line to your adapter over the USB serial port or your private LAN.",
            "In OffGrid, add a Wi-Fi sense. Your adapter sends a short line such as {\"wifi\": \"3 nearby networks, signal steady\"}.",
        ],
        "safety": [
            "Use it only as a passive listener. Never deauthenticate, jam, connect to other people's networks, or capture their traffic.",
            "Keep the antenna away from the flight controller and compass, and test for interference on the bench.",
            "Follow radio laws in your country.",
        ],
        "limits": "It sees Wi-Fi devices, not people. A person without a phone is invisible. Walls, trees, and antenna angle change the signal. Treat a change as a hint.",
        "privacy": "Store counts and short summaries only. Do not keep MAC addresses, network names, or raw captures.",
        "offgrid": "Add a Wi-Fi sense, then send {\"wifi\": \"short summary\"} from your adapter or type wifi: short summary in the simulator.",
    },
    {
        "id": "sonar",
        "kind": "sonar",
        "name": "Sonar ping sense",
        "summary": "Measure the distance to nearby objects with an ultrasonic pulse.",
        "best_for": "Slow indoor flight, low light, and a low-cost obstacle check.",
        "difficulty": "Easy (about 1 hour)",
        "parts": [
            "HC-SR04 for dry indoor use, or JSN-SR04T for outdoor use",
            "A 5 V BEC",
            "An ESP32 or Arduino Nano to read the sensor",
            "Four jumper wires and a small bracket",
            "Two resistors (1 kOhm and 2 kOhm) if the board runs at 3.3 V and the sensor runs at 5 V",
        ],
        "tools": [
            "Computer with Arduino IDE",
            "Tape measure",
            "Small screwdriver",
        ],
        "steps": [
            "Wire VCC to 5 V, GND to ground, and TRIG and ECHO to two digital pins on the microcontroller.",
            "If the microcontroller runs at 3.3 V, make a divider on ECHO: 1 kOhm from ECHO to the pin, and 2 kOhm from the pin to ground.",
            "Trigger a ping: set TRIG high for 10 microseconds, then low. Measure how long ECHO stays high, in microseconds.",
            "Distance in metres = time in microseconds x 0.000343 / 2. The speed of sound is about 343 m/s.",
            "Take the median of five pings and print one JSON line every half second, for example {\"front_m\": 2.4}.",
            "Test with a tape measure at 0.5 m, 1 m, and 3 m. Check that soft cloth and wind do not make wild values.",
        ],
        "install": [
            "Point it forward or down, clear of the props and landing gear. Keep it away from the camera lens and holes that block sound.",
            "Use foam tape or rubber grommets so motor vibration does not add false echoes.",
            "Power it from a separate 5 V BEC, not the flight controller rail unless the manual allows it.",
            "Check the reading holds steady with the motors off. Then run a low-power motor test on the bench with the props removed.",
            "In OffGrid, add a sonar sense. Your adapter sends {\"sonar\": {\"front_m\": 2.4}}.",
        ],
        "safety": [
            "Remove the props for every bench test.",
            "Keep the sensor away from the compass and flight controller wiring.",
            "A low reading means something is close. OffGrid stops the flight and returns home when a distance reading is under 1 m.",
        ],
        "limits": "HC-SR04 works best from about 2 cm to 4 m, indoors and in still air. Soft surfaces, wind, and prop noise reduce range. It does not replace the drone's own flight sensors.",
        "privacy": "A distance reading does not identify anyone.",
        "offgrid": "Add a sonar sense, then send {\"sonar\": {\"front_m\": 2.4}} from your adapter or type sonar front_m: 2.4 in the simulator.",
    },
    {
        "id": "lidar",
        "kind": "lidar",
        "name": "Lidar sense",
        "summary": "Get finer distance readings and a simple view of obstacles with laser light.",
        "best_for": "Outdoor distance checks, low obstacles, and simple mapping.",
        "difficulty": "Moderate (1-2 hours)",
        "parts": [
            "A small lidar module: TF-Luna or TFmini-S for one-point distance, or LD19 or D500 for a 360-degree scan",
            "A USB-to-TTL adapter for setup",
            "A 5 V BEC",
            "A microcontroller or companion board with a free UART",
            "A soft mount and a short cable",
        ],
        "tools": [
            "Computer with the vendor setup tool",
            "Small screwdriver",
        ],
        "steps": [
            "Read the module datasheet first. Check its supply voltage range and whether its data pins are 3.3 V.",
            "Power it from the 5 V BEC and connect TX, RX, and GND to the microcontroller UART. Never connect a 5 V data line to a 3.3 V pin.",
            "Test with the vendor tool on the bench. Note the baud rate and frame format.",
            "Read frames in your sketch and keep the nearest valid distance. For a single-point module print {\"nearest_m\": 1.4}. For a 360-degree scan, print the shortest return in a few directions, such as {\"front_m\": 2.1, \"left_m\": 1.4, \"right_m\": 3.0}.",
            "Ignore zero readings and values above the module's rated range. Take the median of a few frames.",
        ],
        "install": [
            "Mount it forward or on top so the lens has a clear view and is not blocked by the props, GPS mast, or landing gear.",
            "Keep the mount soft so motor vibration does not shake the scan.",
            "Aim it slightly down so the scan sees low obstacles and the ground, not only the sky.",
            "Test on the bench with a wall and a chair at known distances.",
            "In OffGrid, add a lidar sense. Your adapter sends {\"lidar\": {\"nearest_m\": 1.4}}.",
        ],
        "safety": [
            "Do not look into the laser aperture. Most small lidar modules are Class 1, but treat the beam with care and read the label.",
            "Do not power the module from the flight controller rail unless the manual allows it.",
            "Keep the lidar and its wires away from the compass.",
        ],
        "limits": "Bright sunlight cuts the range of low-cost modules. Rain, dust, and fog change readings. A scan gives distances, not names. It does not replace the drone's own collision sensor.",
        "privacy": "Distance and shape data do not identify people.",
        "offgrid": "Add a lidar sense, then send {\"lidar\": {\"nearest_m\": 1.4}} from your adapter or type lidar nearest_m: 1.4 in the simulator.",
    },
    {
        "id": "custom",
        "kind": "custom",
        "name": "Custom sensor",
        "summary": "Add any small, safe, low-power sensor and send its reading to your agent.",
        "best_for": "Temperature, humidity, soil moisture, light, air quality, and other local measurements.",
        "difficulty": "Easy to moderate (depends on the sensor)",
        "parts": [
            "An ESP32, Arduino Nano, or a small companion board",
            "A safe low-power sensor: temperature, humidity, soil moisture, air quality, light, or a similar part",
            "A 5 V BEC or a small separate battery",
            "A mount, short wires, and a vented case for air sensors",
        ],
        "tools": [
            "Computer with Arduino IDE",
            "Multimeter",
            "Small screwdriver",
        ],
        "steps": [
            "Pick a sensor that is safe and low power. Do not attach weapons, explosives, burners, lasers above Class 1, or anything that sprays chemicals.",
            "Wire the sensor to the microcontroller using its datasheet. Check the supply voltage and logic level.",
            "Write a small sketch that reads the sensor and prints one JSON line every second with short names, for example {\"air_temp_c\": 21.5, \"humidity_pct\": 48}.",
            "Clamp bad numbers and drop readings that do not parse. Keep the output small and stable.",
            "Test the sensor on the bench next to a known reference before you fit it.",
        ],
        "install": [
            "Mount the sensor where it can measure what you want: in the air stream for air, in the soil for soil. Keep it out of direct prop wash when that would distort the reading.",
            "Keep the case light and balanced. Put it near the centre of gravity.",
            "Keep wires away from props and motor wires, and secure every connector.",
            "Do not wire into the flight controller. Use a separate board and power rail.",
            "In OffGrid, add a custom sense with a short name. Your adapter sends {\"custom\": [{\"name\": \"soil probe\", \"reading\": \"22% moisture\"}]}.",
        ],
        "safety": [
            "No weapon, explosive, poison, or harmful payload. OffGrid refuses harmful missions.",
            "Check that the sensor, its battery, and its radio do not interfere with your drone's control link.",
            "Re-check payload weight, balance, and preflight after every change.",
            "Follow local drone, radio, and environmental laws.",
        ],
        "limits": "Cheap sensors drift and need calibration. The agent sees only the short reading you send, not the raw data.",
        "privacy": "Share only the readings you need. Do not send personal data.",
        "offgrid": "Add a custom sense, then send {\"custom\": [{\"name\": \"probe\", \"reading\": \"22% moisture\"}]} from your adapter or type custom probe: 22% moisture in the simulator.",
    },
]

_GUIDES_BY_ID = {guide["id"]: guide for guide in ATTACHMENT_GUIDES}


# ---------------------------------------------------------------------------
# Cleaning helpers
# ---------------------------------------------------------------------------

def _profile_text(
    value: Any,
    label: str,
    *,
    limit: int,
    allow_empty: bool = False,
    redact: bool = True,
) -> str:
    if value is None:
        text = ""
    elif isinstance(value, str):
        text = value
    else:
        raise DroneAgentError(f"{label} must be text")
    if _CONTROL_RE.search(text):
        raise DroneAgentError(f"{label} must not contain control characters")
    text = re.sub(r"\s+", " ", text).strip()
    if not text and not allow_empty:
        raise DroneAgentError(f"{label} is required")
    if len(text) > limit:
        raise DroneAgentError(f"{label} is too long (maximum {limit} characters)")
    if redact:
        text = redact_secrets(text, limit)
    return text


def _reading_text(value: Any, label: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise DroneAgentError(f"{label} must be text")
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", value)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    if len(text) > MAX_SURROUNDING_LINE_CHARS:
        raise DroneAgentError(
            f"{label} is too long (maximum {MAX_SURROUNDING_LINE_CHARS} characters)"
        )
    return redact_secrets(text, MAX_SURROUNDING_LINE_CHARS)


def _text_lines(value: Any, label: str) -> List[str]:
    items: List[Any]
    if value is None:
        return []
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    elif isinstance(value, Mapping):
        unknown = set(value) - {"summary", "lines", "notes"}
        if unknown:
            raise DroneAgentError(
                f"{label} has unknown fields: " + ", ".join(sorted(map(str, unknown)))
            )
        items = []
        if "summary" in value and value.get("summary") is not None:
            items.append(value.get("summary"))
        for key in ("lines", "notes"):
            raw = value.get(key)
            if raw is None:
                continue
            if isinstance(raw, str):
                items.append(raw)
            elif isinstance(raw, (list, tuple)):
                items.extend(raw)
            else:
                raise DroneAgentError(f"{label} {key} must be text or a list of text lines")
    else:
        raise DroneAgentError(f"{label} must be text or a list of text lines")
    lines: List[str] = []
    for item in items:
        text = _reading_text(item, label)
        if text:
            lines.append(text)
    if len(lines) > MAX_SURROUNDING_LINES:
        raise DroneAgentError(
            f"{label} has too many lines (maximum {MAX_SURROUNDING_LINES})"
        )
    return lines


def _distance_value(value: Any, label: str) -> float:
    if isinstance(value, bool) or value is None:
        raise DroneAgentError(f"{label} must be a number of metres")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise DroneAgentError(f"{label} must be a number of metres") from exc
    if not math.isfinite(number):
        raise DroneAgentError(f"{label} must be a finite number")
    if number < 0.0 or number > MAX_DISTANCE_M:
        raise DroneAgentError(
            f"{label} must be between 0 and {MAX_DISTANCE_M:g} metres"
        )
    return round(number, 2)


def _distance_block(value: Any, label: str) -> Dict[str, Any]:
    lines: List[str] = []
    distances: Dict[str, float] = {}
    if value is None:
        return {"lines": [], "distances": {}, "text_distances": []}
    if isinstance(value, bool):
        raise DroneAgentError(f"{label} must be a number, text, or an object")
    if isinstance(value, (int, float)):
        distances["nearest"] = _distance_value(value, label)
    elif isinstance(value, (str, list, tuple)):
        lines = _text_lines(value, label)
    elif isinstance(value, Mapping):
        if not value:
            raise DroneAgentError(f"{label} has no readings")
        for raw_key, raw_value in value.items():
            key = re.sub(r"\s+", "_", str(raw_key).strip().lower())
            if key in ("summary", "lines", "notes"):
                lines.extend(_text_lines(raw_value, f"{label} {key}"))
                continue
            base = key[:-2] if key.endswith("_m") else key
            if not _LABEL_RE.fullmatch(base):
                raise DroneAgentError(f"{label} has an invalid field: {raw_key}")
            distances[base] = _distance_value(raw_value, f"{label} {raw_key}")
    else:
        raise DroneAgentError(f"{label} must be a number, text, or an object")
    if len(lines) > MAX_SURROUNDING_LINES:
        raise DroneAgentError(
            f"{label} has too many lines (maximum {MAX_SURROUNDING_LINES})"
        )
    return {
        "lines": lines,
        "distances": distances,
        "text_distances": _text_distances(lines),
    }


def _text_distances(lines: Sequence[str]) -> List[float]:
    """Read simple metre distances from free text such as 'front 0.4 m'."""
    found: List[float] = []
    for line in lines:
        for match in _TEXT_DISTANCE_RE.finditer(line):
            value = float(match.group(1))
            unit = match.group(2).lower()
            if unit == "cm":
                value /= 100.0
            elif unit == "mm":
                value /= 1000.0
            value = round(value, 2)
            if 0.0 <= value <= MAX_DISTANCE_M:
                found.append(value)
    return found


def _custom_items(value: Any) -> List[Dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, str):
        items: List[Any] = [{"name": "custom", "reading": value}]
    elif isinstance(value, Mapping):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        raise DroneAgentError("custom must be an object, text, or a list of readings")
    if len(items) > MAX_CUSTOM_SENSORS:
        raise DroneAgentError(
            f"custom has too many sensors (maximum {MAX_CUSTOM_SENSORS})"
        )
    out: List[Dict[str, Any]] = []
    for index, item in enumerate(items, 1):
        if isinstance(item, str):
            item = {"name": "custom", "reading": item}
        if not isinstance(item, Mapping):
            raise DroneAgentError(f"custom sensor {index} must be an object or text")
        unknown = set(item) - {"name", "reading", "value", "distance_m", "distance"}
        if unknown:
            raise DroneAgentError(
                f"custom sensor {index} has unknown fields: "
                + ", ".join(sorted(map(str, unknown)))
            )
        raw_name = item.get("name", "custom")
        if raw_name is None:
            raw_name = "custom"
        if not isinstance(raw_name, str):
            raise DroneAgentError(f"custom sensor {index} name must be text")
        name = re.sub(r"[\x00-\x1f\x7f]+", " ", raw_name)
        name = re.sub(r"\s+", " ", name).strip() or "custom"
        if len(name) > 40:
            raise DroneAgentError(f"custom sensor {index} name is too long (maximum 40 characters)")
        name = redact_secrets(name, 40)
        raw_distance = item.get("distance_m", item.get("distance"))
        distance: Optional[float] = None
        if raw_distance is not None:
            distance = _distance_value(raw_distance, f"custom sensor {index} distance")
        raw_reading = item.get("reading", item.get("value"))
        reading = ""
        if raw_reading is not None:
            if isinstance(raw_reading, bool):
                reading = "yes" if raw_reading else "no"
            elif isinstance(raw_reading, (int, float)):
                if not math.isfinite(float(raw_reading)):
                    raise DroneAgentError(
                        f"custom sensor {index} reading must be a finite number"
                    )
                reading = f"{float(raw_reading):g}"
            elif isinstance(raw_reading, str):
                reading = _reading_text(raw_reading, f"custom sensor {index} reading")
            else:
                raise DroneAgentError(
                    f"custom sensor {index} reading must be text or a number"
                )
        if not reading and distance is not None:
            reading = f"{distance:g} m"
        if not reading:
            raise DroneAgentError(f"custom sensor {index} needs a reading")
        if distance is None:
            parsed = _text_distances([reading])
            if parsed:
                distance = min(parsed)
        out.append({"name": name, "reading": reading, "distance_m": distance})
    return out


def _summary_for(snapshot: Mapping[str, Any]) -> str:
    parts: List[str] = []
    camera = snapshot.get("camera") or []
    if camera:
        parts.append("Camera: " + "; ".join(camera))
    wifi = snapshot.get("wifi") or []
    if wifi:
        parts.append("Wi-Fi: " + "; ".join(wifi))
    for kind in ("sonar", "lidar"):
        block = snapshot.get(kind) or {}
        lines = list(block.get("lines") or [])
        distances = block.get("distances") or {}
        chunks = lines + [
            f"{label} {float(value):g} m" for label, value in distances.items()
        ]
        if chunks:
            parts.append(kind.capitalize() + ": " + ", ".join(chunks))
    for item in snapshot.get("custom") or []:
        parts.append(
            "Custom " + str(item.get("name") or "sensor") + ": " + str(item.get("reading") or "")
        )
    notes = snapshot.get("notes") or []
    if notes:
        parts.append("Notes: " + "; ".join(notes))
    summary = " | ".join(parts)
    if len(summary) > MAX_SURROUNDING_SUMMARY_CHARS:
        summary = summary[: MAX_SURROUNDING_SUMMARY_CHARS - 1].rstrip() + "…"
    return summary


def normalize_surroundings(
    value: Any, *, simulated: bool = False
) -> Optional[Dict[str, Any]]:
    """Validate short sensor readings and return a bounded snapshot.

    Accepted top-level keys: ``camera``, ``wifi``, ``sonar``, ``lidar``,
    ``custom``, and ``notes``.  Text fields take a string, a list of strings,
    or an object with ``summary``, ``lines``, or ``notes``.  ``sonar`` and
    ``lidar`` also take distance objects such as ``{"front_m": 2.4}``.
    ``custom`` takes ``{"name", "reading", "distance_m"}`` objects.
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise DroneAgentError("surroundings must be an object")
    unknown = set(value) - set(ATTACHMENT_KINDS) - {"notes"}
    if unknown:
        raise DroneAgentError(
            "surroundings has unknown fields: " + ", ".join(sorted(map(str, unknown)))
        )
    if not value:
        raise DroneAgentError("surroundings has no readings")
    camera = _text_lines(value.get("camera"), "camera") if "camera" in value else []
    wifi = _text_lines(value.get("wifi"), "wifi") if "wifi" in value else []
    notes = _text_lines(value.get("notes"), "notes") if "notes" in value else []
    sonar = (
        _distance_block(value.get("sonar"), "sonar")
        if "sonar" in value
        else {"lines": [], "distances": {}, "text_distances": []}
    )
    lidar = (
        _distance_block(value.get("lidar"), "lidar")
        if "lidar" in value
        else {"lines": [], "distances": {}, "text_distances": []}
    )
    custom = _custom_items(value.get("custom")) if "custom" in value else []
    nearest: List[float] = []
    nearest.extend(sonar["distances"].values())
    nearest.extend(sonar.get("text_distances") or [])
    nearest.extend(lidar["distances"].values())
    nearest.extend(lidar.get("text_distances") or [])
    for item in custom:
        if item.get("distance_m") is not None:
            nearest.append(float(item["distance_m"]))
    snapshot: Dict[str, Any] = {
        "camera": camera,
        "wifi": wifi,
        "sonar": sonar,
        "lidar": lidar,
        "custom": custom,
        "notes": notes,
        "nearest_m": min(nearest) if nearest else None,
        "simulated": bool(simulated),
    }
    if not (
        camera
        or wifi
        or notes
        or sonar["lines"]
        or sonar["distances"]
        or lidar["lines"]
        or lidar["distances"]
        or custom
    ):
        raise DroneAgentError("surroundings has no readings")
    snapshot["summary"] = _summary_for(snapshot)
    return snapshot


def surroundings_summary(snapshot: Any) -> str:
    """Return the short text summary for a normalized surroundings snapshot."""
    if isinstance(snapshot, Mapping):
        return str(snapshot.get("summary") or "")
    return ""


# ---------------------------------------------------------------------------
# Suggestions
# ---------------------------------------------------------------------------

def suggest_attachments(
    drone: Mapping[str, Any], attachments: Sequence[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    """Suggest build guides for senses the drone does not have yet."""
    kinds = {
        str(item.get("kind") or "")
        for item in attachments
        if isinstance(item, Mapping)
    }
    suggestions: List[Dict[str, Any]] = []

    def add(guide_id: str, reason: str) -> None:
        guide = _GUIDES_BY_ID[guide_id]
        suggestions.append(
            {
                "id": guide["id"],
                "kind": guide["kind"],
                "name": guide["name"],
                "reason": reason,
            }
        )

    if "camera" not in kinds:
        if drone.get("camera_url"):
            add(
                "camera",
                "A camera URL is saved. Add a camera sense so your agent can describe what it sees.",
            )
        else:
            add(
                "camera",
                "This drone has no camera sense yet, so your agent cannot see. A camera gives it short captions.",
            )
    if "wifi" not in kinds and str(drone.get("kind") or "") != "camera":
        add(
            "wifi",
            "Wi-Fi sensing notices nearby devices and signal changes without connecting to them.",
        )
    if "sonar" not in kinds and "lidar" not in kinds:
        add(
            "sonar",
            "No distance sense yet. A sonar ping is a low-cost way to spot close obstacles and help the agent stop in time.",
        )
        add(
            "lidar",
            "Lidar gives finer distance readings and a simple obstacle view, with a better range in daylight.",
        )
    elif "sonar" not in kinds and "lidar" in kinds:
        add(
            "sonar",
            "Lidar can struggle in bright sun or rain. A sonar ping is a cheap backup for close, slow flight.",
        )
    elif "lidar" not in kinds and "sonar" in kinds:
        add(
            "lidar",
            "Sonar has a short range and dislikes wind. Lidar adds finer distance readings and simple mapping.",
        )
    if "custom" not in kinds:
        add(
            "custom",
            "Add any small, safe sensor (air, soil, temperature, light) with the custom sensor recipe.",
        )
    return suggestions


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

class DroneAgents:
    """Private local store for agent profiles, memories, and drone senses."""

    def __init__(
        self,
        root: Path,
        *,
        drones: DroneCenter,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.root = Path(root)
        self.drones = drones
        self.clock = clock
        self.state_dir = self.root / STATE_DIRECTORY
        self.state_file = self.state_dir / STATE_FILENAME
        self._lock = threading.RLock()

    # -- storage ---------------------------------------------------------
    def _now(self) -> float:
        try:
            return float(self.clock())
        except (TypeError, ValueError):
            return time.time()

    def _check_paths(self) -> None:
        for path in (self.root / ".offgrid", self.state_dir, self.state_file):
            if is_link_like(path):
                raise DroneAgentError(
                    f"drone agent state path is a link or junction; remove it first: {path}"
                )

    def _empty_state(self) -> Dict[str, Any]:
        return {"version": SCHEMA_VERSION, "agents": {}}

    @classmethod
    def _normalize_memories(cls, entries: Any) -> List[Dict[str, Any]]:
        clean: List[Dict[str, Any]] = []
        seen = set()
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            text = str(entry.get("text") or "")
            if not text:
                continue
            kind = str(entry.get("kind") or "note")[:20]
            at = entry.get("at")
            ident = entry.get("id")
            if not isinstance(ident, str) or not ident.startswith("mem-") or ident in seen:
                ident = _legacy_memory_id(kind, at, text)
            while ident in seen:
                ident = _legacy_memory_id(kind, at, text + ident)
            seen.add(ident)
            reviewed = entry.get("reviewed")
            pinned = entry.get("pinned")
            clean.append(
                {
                    "id": ident,
                    "at": at,
                    "kind": kind,
                    "text": text[:MAX_MEMORY_CHARS],
                    "pinned": pinned if isinstance(pinned, bool) else False,
                    "reviewed": reviewed if isinstance(reviewed, bool) else True,
                }
            )
        return cls._trim_memories(clean)

    @staticmethod
    def _trim_memories(entries: Sequence[Any]) -> List[Dict[str, Any]]:
        """Bound the memory list, keeping pinned notes and reviewed notes longer."""
        items = [
            entry for entry in entries if isinstance(entry, dict) and entry.get("text")
        ]
        if len(items) <= MAX_MEMORIES:
            return items
        indexed = list(enumerate(items))
        pinned = [(index, entry) for index, entry in indexed if entry.get("pinned")]
        reviewed = [
            (index, entry)
            for index, entry in indexed
            if not entry.get("pinned") and entry.get("reviewed", True)
        ]
        unreviewed = [
            (index, entry)
            for index, entry in indexed
            if not entry.get("pinned") and not entry.get("reviewed", True)
        ]
        chosen: List[Tuple[int, Dict[str, Any]]] = []
        for group in (pinned, reviewed, unreviewed):
            for pair in reversed(group):
                if len(chosen) >= MAX_MEMORIES:
                    break
                chosen.append(pair)
        chosen.sort(key=lambda pair: pair[0])
        return [entry for _, entry in chosen]

    @staticmethod
    def _normalize_hails(entries: Any) -> List[Dict[str, Any]]:
        clean: List[Dict[str, Any]] = []
        seen = set()
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            text = str(entry.get("text") or "").strip()
            if not text:
                continue
            ident = entry.get("id")
            if not isinstance(ident, str) or not ident.startswith("hail-") or ident in seen:
                ident = "hail-" + uuid.uuid4().hex[:10]
            while ident in seen:
                ident = "hail-" + uuid.uuid4().hex[:10]
            seen.add(ident)
            name = str(entry.get("name") or "").strip()[:MAX_HAIL_NAME_CHARS] or "Hail"
            clean.append(
                {
                    "id": ident,
                    "name": name,
                    "text": text[:MAX_HAIL_TEXT_CHARS],
                    "created_at": entry.get("created_at"),
                }
            )
            if len(clean) >= MAX_HAILS:
                break
        return clean

    def _load_locked(self) -> Dict[str, Any]:
        self._check_paths()
        if not self.state_file.exists():
            return self._empty_state()
        try:
            raw = self.state_file.read_text(encoding="utf-8")
        except OSError as exc:
            raise DroneAgentError(f"drone agent state could not be read: {exc}") from exc
        try:
            data = json.loads(raw)
        except ValueError:
            backup = self.state_file.with_name(self.state_file.name + ".corrupt")
            try:
                if is_link_like(backup):
                    raise DroneAgentError(
                        "drone agent corrupt-state backup is a link or junction"
                    )
                write_private_text(backup, raw)
                self.state_file.unlink()
            except OSError as exc:
                raise DroneAgentError(
                    "drone agent state is not valid JSON and could not be backed up: "
                    f"{exc}"
                ) from exc
            return self._empty_state()
        if not isinstance(data, dict) or data.get("version") != SCHEMA_VERSION:
            raise DroneAgentError("drone agent state has an unexpected format or version")
        state = self._empty_state()
        agents = data.get("agents")
        if isinstance(agents, dict):
            clean: Dict[str, Dict[str, Any]] = {}
            for key, record in list(agents.items())[:MAX_STATE_RECORDS]:
                if not isinstance(record, dict):
                    continue
                item = copy.deepcopy(record)
                ident = str(key)[:80]
                item["drone_id"] = ident
                if item.get("agent") is not None and not isinstance(item.get("agent"), dict):
                    item["agent"] = None
                if not isinstance(item.get("attachments"), list):
                    item["attachments"] = []
                item["attachments"] = [
                    entry for entry in item["attachments"] if isinstance(entry, dict)
                ][:MAX_ATTACHMENTS]
                item["memories"] = self._normalize_memories(item.get("memories"))
                item["hails"] = self._normalize_hails(item.get("hails"))
                clean[ident] = item
            state["agents"] = clean
        return state

    def _save_locked(self, state: Dict[str, Any]) -> None:
        self._check_paths()
        ensure_private_dir(self.state_dir)
        agents = state.get("agents")
        if not isinstance(agents, dict):
            agents = {}
        state["agents"] = dict(list(agents.items())[:MAX_STATE_RECORDS])
        payload = json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        write_private_text(self.state_file, payload)
        harden_file(self.state_file)

    def _require_drone(self, drone_id: Any) -> Dict[str, Any]:
        try:
            return self.drones.get_drone(drone_id)
        except DroneError as exc:
            raise DroneAgentError(str(exc)) from None

    @staticmethod
    def _key(drone_id: Any) -> str:
        if not isinstance(drone_id, str) or not drone_id.strip():
            raise DroneAgentError("a drone id is required")
        return drone_id.strip()[:80]

    def _record_locked(
        self, state: Dict[str, Any], key: str, *, create: bool = False
    ) -> Optional[Dict[str, Any]]:
        record = state["agents"].get(key)
        if record is not None:
            return record
        if not create:
            return None
        if len(state["agents"]) >= MAX_STATE_RECORDS:
            raise DroneAgentError(
                f"drone agent store is full (maximum {MAX_STATE_RECORDS} drones)"
            )
        record = {
            "drone_id": key,
            "agent": None,
            "attachments": [],
            "memories": [],
            "hails": [],
            "created_at": self._now(),
            "updated_at": self._now(),
        }
        state["agents"][key] = record
        return record

    @staticmethod
    def _clean_agent_payload(
        name: Any, role: Any, style: Any, traits: Any
    ) -> Dict[str, Any]:
        clean_name = _profile_text(
            name, "agent name", limit=MAX_AGENT_NAME_CHARS
        )
        clean_role = _profile_text(
            role, "agent role", limit=MAX_AGENT_ROLE_CHARS, allow_empty=True
        )
        if style is None:
            clean_style = "calm"
        elif isinstance(style, str):
            clean_style = style.strip().lower()
        else:
            raise DroneAgentError("agent style must be text")
        if clean_style not in AGENT_STYLES:
            raise DroneAgentError(
                "agent style must be one of: " + ", ".join(AGENT_STYLES)
            )
        if traits is None:
            raw_traits: List[Any] = []
        elif isinstance(traits, str):
            raw_traits = [part for part in traits.split(",")]
        elif isinstance(traits, (list, tuple)):
            raw_traits = list(traits)
        else:
            raise DroneAgentError("agent traits must be a list of short words")
        if len(raw_traits) > MAX_AGENT_TRAITS:
            raise DroneAgentError(
                f"agent traits are limited to {MAX_AGENT_TRAITS} items"
            )
        clean_traits: List[str] = []
        seen = set()
        for item in raw_traits:
            trait = _profile_text(
                item, "agent trait", limit=MAX_TRAIT_CHARS, allow_empty=True
            )
            if not trait:
                continue
            folded = trait.casefold()
            if folded in seen:
                continue
            seen.add(folded)
            clean_traits.append(trait)
        combined = " ".join([clean_name, clean_role] + clean_traits)
        if contains_harmful_text(combined):
            raise DroneAgentError(
                "agent name, role, or traits contain harmful words; choose a safe, helpful personality"
            )
        if _IMPERSONATION_RE.search(combined):
            raise DroneAgentError(
                "an agent must not claim to be police, fire, medical, or emergency services"
            )
        return {
            "name": clean_name,
            "role": clean_role,
            "style": clean_style,
            "traits": clean_traits,
        }

    # -- agents ----------------------------------------------------------
    def get_agent(self, drone_id: Any) -> Optional[Dict[str, Any]]:
        drone = self._require_drone(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if not record or not isinstance(record.get("agent"), dict):
                return None
            return copy.deepcopy(record["agent"])

    def save_agent(
        self,
        drone_id: Any,
        *,
        name: Any,
        role: Any = "",
        style: Any = "calm",
        traits: Any = None,
    ) -> Dict[str, Any]:
        drone = self._require_drone(drone_id)
        payload = self._clean_agent_payload(name, role, style, traits)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"], create=True)
            assert record is not None
            now = self._now()
            previous = record.get("agent") if isinstance(record.get("agent"), dict) else {}
            agent = dict(payload)
            agent["created_at"] = previous.get("created_at", now)
            agent["updated_at"] = now
            record["agent"] = agent
            record["updated_at"] = now
            self._save_locked(state)
            return copy.deepcopy(agent)

    def remove_agent(self, drone_id: Any) -> bool:
        drone = self._require_drone(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if not record:
                return False
            had_agent = record.get("agent") is not None or bool(record.get("memories"))
            if not had_agent:
                return False
            record["agent"] = None
            record["memories"] = []
            record["updated_at"] = self._now()
            self._save_locked(state)
            return True

    def export_agent(self, drone_id: Any) -> Dict[str, Any]:
        """Return a movable copy of a drone's agent, memory journal, and hails."""
        drone = self._require_drone(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if not record or not isinstance(record.get("agent"), dict):
                raise DroneAgentError("this drone has no agent to save")
            return {
                "agent": copy.deepcopy(record["agent"]),
                "memories": copy.deepcopy(record.get("memories") or []),
                "hails": copy.deepcopy(record.get("hails") or []),
                "drone_id": drone["id"],
                "drone_name": str(drone.get("name") or drone["id"]),
                "exported_at": self._now(),
            }

    def import_agent(
        self,
        drone_id: Any,
        payload: Any,
        *,
        replace: bool = False,
        extra_memory: Any = "",
    ) -> Dict[str, Any]:
        """Give a drone an agent, memories, and hails from an exported copy."""
        drone = self._require_drone(drone_id)
        if not isinstance(payload, Mapping):
            raise DroneAgentError("agent copy must be an object")
        raw_agent = payload.get("agent")
        if not isinstance(raw_agent, Mapping):
            raise DroneAgentError("agent copy is missing its agent profile")
        profile = self._clean_agent_payload(
            raw_agent.get("name"),
            raw_agent.get("role", ""),
            raw_agent.get("style", "calm"),
            raw_agent.get("traits"),
        )
        memories = self._normalize_memories(payload.get("memories"))
        hails = self._normalize_hails(payload.get("hails"))
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"], create=True)
            assert record is not None
            if isinstance(record.get("agent"), dict) and not replace:
                raise DroneAgentError(
                    "the target drone already has an agent; choose a spare drone or replace it"
                )
            now = self._now()
            previous = record.get("agent") if isinstance(record.get("agent"), dict) else {}
            agent = dict(profile)
            agent["created_at"] = previous.get("created_at", now)
            agent["updated_at"] = now
            record["agent"] = agent
            record["memories"] = memories
            record["hails"] = hails
            record["updated_at"] = now
            note = str(extra_memory or "").strip()
            if note:
                self._store_memory_locked(record, "handover", note)
            self._save_locked(state)
            return {
                "agent": copy.deepcopy(agent),
                "memories": len(record.get("memories") or []),
                "hails": len(record.get("hails") or []),
            }

    def clear_persona(self, drone_id: Any) -> bool:
        """Remove an agent, its memories, and hails but keep its senses."""
        drone = self._require_drone(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if not record:
                return False
            had = (
                record.get("agent") is not None
                or bool(record.get("memories"))
                or bool(record.get("hails"))
            )
            if not had:
                return False
            record["agent"] = None
            record["memories"] = []
            record["hails"] = []
            record["updated_at"] = self._now()
            self._save_locked(state)
            return True

    def remove_for_drone(self, drone_id: Any) -> bool:
        key = self._key(drone_id)
        with self._lock:
            state = self._load_locked()
            if key not in state["agents"]:
                return False
            del state["agents"][key]
            self._save_locked(state)
            return True

    # -- memory ----------------------------------------------------------
    def _memory_entries(
        self, record: Mapping[str, Any], *, require_agent: bool = True
    ) -> List[Dict[str, Any]]:
        if require_agent and not isinstance(record.get("agent"), dict):
            return []
        return [
            copy.deepcopy(entry)
            for entry in record.get("memories") or []
            if isinstance(entry, dict) and entry.get("text")
        ]

    def memories(self, drone_id: Any) -> List[Dict[str, Any]]:
        drone = self._require_drone(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None:
                return []
            return self._memory_entries(record)

    def memory_lines(
        self,
        drone_id: Any,
        *,
        limit: int = MAX_MEMORY_PROMPT_LINES,
        max_chars: int = MAX_MEMORY_PROMPT_CHARS,
    ) -> List[str]:
        """Return short memories for a prompt, oldest first.

        Pinned notes come first, then reviewed notes, then unreviewed notes.
        """
        drone = self._require_drone(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None:
                return []
            entries = self._memory_entries(record)
        bound = max(1, min(int(limit), MAX_MEMORY_PROMPT_LINES))
        indexed = list(enumerate(entries))
        order: List[int] = []
        for index, entry in indexed:
            if entry.get("pinned"):
                order.append(index)
        for index, entry in reversed(indexed):
            if not entry.get("pinned") and entry.get("reviewed", True):
                order.append(index)
        for index, entry in reversed(indexed):
            if not entry.get("pinned") and not entry.get("reviewed", True):
                order.append(index)
        picked: List[int] = []
        for index in order:
            if len(picked) >= bound:
                break
            picked.append(index)
        picked.sort()
        chosen: List[str] = []
        total = 0
        for index in picked:
            text = str(entries[index].get("text") or "")
            if not text:
                continue
            if total + len(text) > max_chars and chosen:
                break
            chosen.append(text[:max_chars])
            total += len(text)
        return chosen

    @staticmethod
    def _clean_memory_text(value: Any) -> str:
        if not isinstance(value, str):
            return ""
        text = re.sub(r"[\x00-\x1f\x7f]+", " ", value)
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            return ""
        text = redact_secrets(text, MAX_MEMORY_CHARS)
        if contains_harmful_text(text):
            return ""
        return text

    def _store_memory_locked(
        self, record: Dict[str, Any], kind: str, text: str, *, reviewed: bool = True
    ) -> bool:
        clean = self._clean_memory_text(text)
        if not clean:
            return False
        now = self._now()
        record.setdefault("memories", []).append(
            {
                "id": "mem-" + uuid.uuid4().hex[:10],
                "at": now,
                "kind": str(kind or "note")[:20],
                "text": clean,
                "pinned": False,
                "reviewed": bool(reviewed),
            }
        )
        record["memories"] = self._trim_memories(record["memories"])
        record["updated_at"] = now
        return True

    def remember(self, drone_id: Any, *, kind: str = "note", text: Any) -> bool:
        drone = self._require_drone(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"], create=True)
            assert record is not None
            if not isinstance(record.get("agent"), dict):
                raise DroneAgentError("this drone has no agent to remember with")
            stored = self._store_memory_locked(record, kind, str(text or ""))
            if stored:
                self._save_locked(state)
            return stored

    def forget_memories(self, drone_id: Any) -> int:
        drone = self._require_drone(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if not record:
                return 0
            count = len(record.get("memories") or [])
            if count == 0:
                return 0
            record["memories"] = []
            record["updated_at"] = self._now()
            self._save_locked(state)
            return count

    def update_memory(
        self,
        drone_id: Any,
        memory_id: Any,
        *,
        text: Any = None,
        pinned: Any = None,
        reviewed: Any = None,
    ) -> Dict[str, Any]:
        """Edit, pin, or mark one memory note as reviewed."""
        drone = self._require_drone(drone_id)
        if not isinstance(memory_id, str) or not memory_id.strip():
            raise DroneAgentError("a memory id is required")
        ident = memory_id.strip()[:80]
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            target = None
            if record is not None:
                target = next(
                    (
                        item
                        for item in record.get("memories") or []
                        if isinstance(item, dict) and item.get("id") == ident
                    ),
                    None,
                )
            if target is None:
                raise DroneAgentError("memory not found")
            changed = False
            if text is not None:
                clean = self._clean_memory_text(text)
                if not clean:
                    raise DroneAgentError("memory text is not usable")
                target["text"] = clean
                changed = True
            if pinned is not None:
                if not isinstance(pinned, bool):
                    raise DroneAgentError("pinned must be true or false")
                target["pinned"] = pinned
                changed = True
            if reviewed is not None:
                if not isinstance(reviewed, bool):
                    raise DroneAgentError("reviewed must be true or false")
                target["reviewed"] = reviewed
                changed = True
            if changed:
                record["memories"] = self._trim_memories(record.get("memories") or [])
                record["updated_at"] = self._now()
                self._save_locked(state)
            return copy.deepcopy(target)

    def delete_memory(self, drone_id: Any, memory_id: Any) -> bool:
        """Delete one memory note by id."""
        drone = self._require_drone(drone_id)
        if not isinstance(memory_id, str) or not memory_id.strip():
            raise DroneAgentError("a memory id is required")
        ident = memory_id.strip()[:80]
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None:
                return False
            memories = record.get("memories") or []
            kept = [
                item
                for item in memories
                if isinstance(item, dict) and item.get("id") != ident
            ]
            if len(kept) == len(memories):
                return False
            record["memories"] = kept
            record["updated_at"] = self._now()
            self._save_locked(state)
            return True

    def review_memories(self, drone_id: Any, memory_ids: Any = None) -> int:
        """Mark every unreviewed note, or only the listed ids, as reviewed."""
        drone = self._require_drone(drone_id)
        wanted = None
        if memory_ids is not None:
            if isinstance(memory_ids, str) or not isinstance(memory_ids, (list, tuple)):
                raise DroneAgentError("memory_ids must be a list of memory ids")
            wanted = {
                str(item).strip()[:80] for item in memory_ids if str(item).strip()
            }
            if not wanted:
                return 0
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None:
                return 0
            changed = 0
            for item in record.get("memories") or []:
                if not isinstance(item, dict):
                    continue
                if wanted is not None and item.get("id") not in wanted:
                    continue
                if not item.get("reviewed", True):
                    item["reviewed"] = True
                    changed += 1
            if changed:
                record["updated_at"] = self._now()
                self._save_locked(state)
            return changed

    def note_flight(
        self,
        drone_id: Any,
        *,
        goal: Any = "",
        outcome: Any = "",
        findings: Any = None,
        surroundings_summary: Any = "",
    ) -> int:
        """Save up to two short memories after an auto-fly run."""
        key = self._key(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, key)
            if record is None or not isinstance(record.get("agent"), dict):
                return 0
            saved = 0
            goal_text = str(goal or "mission").strip() or "mission"
            outcome_text = str(outcome or "flight finished").strip() or "flight finished"
            finding_list = []
            if isinstance(findings, (list, tuple)):
                for item in findings[:2]:
                    text = str(item or "").strip()
                    if text:
                        finding_list.append(text[:100])
            flight = "Flight: " + goal_text[:110] + " -> " + outcome_text[:100]
            if finding_list:
                flight += "; found: " + " | ".join(finding_list)
            if self._store_memory_locked(record, "flight", flight, reviewed=False):
                saved += 1
            seen = str(surroundings_summary or "").strip()
            if seen and self._store_memory_locked(
                record, "seen", "Saw: " + seen, reviewed=False
            ):
                saved += 1
            if saved:
                self._save_locked(state)
            return saved

    # -- hails -----------------------------------------------------------
    @staticmethod
    def _clean_hail_text(value: Any) -> str:
        if not isinstance(value, str):
            raise DroneAgentError("hail text must be text")
        text = re.sub(r"[\x00-\x1f\x7f]+", " ", value)
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            raise DroneAgentError("hail text is required")
        if contains_harmful_text(text):
            raise DroneAgentError("hail text contains harmful words")
        text = redact_secrets(text, MAX_HAIL_TEXT_CHARS)
        if contains_harmful_text(text):
            raise DroneAgentError("hail text contains harmful words")
        return text

    def hails(self, drone_id: Any) -> List[Dict[str, Any]]:
        drone = self._require_drone(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None:
                return []
            return copy.deepcopy(
                [item for item in record.get("hails") or [] if isinstance(item, dict)]
            )

    def add_hail(self, drone_id: Any, *, name: Any = "", text: Any) -> Dict[str, Any]:
        """Save one short fixed spoken line for a drone."""
        drone = self._require_drone(drone_id)
        clean_text = self._clean_hail_text(text)
        clean_name = (
            _profile_text(name, "hail name", limit=MAX_HAIL_NAME_CHARS, allow_empty=True)
            if name is not None
            else ""
        )
        if not clean_name:
            clean_name = "Hail"
        if contains_harmful_text(clean_name):
            raise DroneAgentError("hail name contains harmful words")
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"], create=True)
            assert record is not None
            hails = record.setdefault("hails", [])
            if len(hails) >= MAX_HAILS:
                raise DroneAgentError(
                    f"a drone can have at most {MAX_HAILS} hails"
                )
            now = self._now()
            hail = {
                "id": "hail-" + uuid.uuid4().hex[:10],
                "name": clean_name,
                "text": clean_text,
                "created_at": now,
            }
            hails.append(hail)
            record["updated_at"] = now
            self._save_locked(state)
            return copy.deepcopy(hail)

    def remove_hail(self, drone_id: Any, hail_id: Any) -> bool:
        drone = self._require_drone(drone_id)
        if not isinstance(hail_id, str) or not hail_id.strip():
            raise DroneAgentError("a hail id is required")
        ident = hail_id.strip()[:80]
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None:
                return False
            hails = record.get("hails") or []
            kept = [
                item
                for item in hails
                if isinstance(item, dict) and item.get("id") != ident
            ]
            if len(kept) == len(hails):
                return False
            record["hails"] = kept
            record["updated_at"] = self._now()
            self._save_locked(state)
            return True

    # -- attachments -----------------------------------------------------
    def attachments(self, drone_id: Any) -> List[Dict[str, Any]]:
        drone = self._require_drone(drone_id)
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None:
                return []
            return copy.deepcopy(record.get("attachments") or [])

    def add_attachment(
        self,
        drone_id: Any,
        *,
        kind: Any,
        name: Any = "",
        notes: Any = "",
    ) -> Dict[str, Any]:
        drone = self._require_drone(drone_id)
        if not isinstance(kind, str):
            raise DroneAgentError("sense kind must be text")
        clean_kind = kind.strip().lower()
        if clean_kind not in ATTACHMENT_KINDS:
            raise DroneAgentError(
                "sense kind must be one of: " + ", ".join(ATTACHMENT_KINDS)
            )
        guide = _GUIDES_BY_ID[clean_kind]
        clean_name = _profile_text(
            name, "sense name", limit=MAX_ATTACHMENT_NAME_CHARS, allow_empty=True
        )
        if not clean_name:
            clean_name = str(guide["name"])
        clean_notes = _profile_text(
            notes, "sense notes", limit=MAX_ATTACHMENT_NOTES_CHARS, allow_empty=True
        )
        combined = clean_name + " " + clean_notes
        if contains_harmful_text(combined):
            raise DroneAgentError("sense name or notes contain harmful words")
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"], create=True)
            assert record is not None
            attachments = record.setdefault("attachments", [])
            if len(attachments) >= MAX_ATTACHMENTS:
                raise DroneAgentError(
                    f"a drone can have at most {MAX_ATTACHMENTS} senses"
                )
            if any(
                str(item.get("kind") or "") == clean_kind
                and str(item.get("name") or "").casefold() == clean_name.casefold()
                for item in attachments
                if isinstance(item, dict)
            ):
                raise DroneAgentError(
                    f"a {clean_kind} sense named {clean_name!r} already exists on this drone"
                )
            now = self._now()
            attachment = {
                "id": "sense-" + uuid.uuid4().hex[:10],
                "kind": clean_kind,
                "name": clean_name,
                "notes": clean_notes,
                "created_at": now,
            }
            attachments.append(attachment)
            record["updated_at"] = now
            self._save_locked(state)
            return copy.deepcopy(attachment)

    def remove_attachment(self, drone_id: Any, attachment_id: Any) -> bool:
        drone = self._require_drone(drone_id)
        if not isinstance(attachment_id, str) or not attachment_id.strip():
            raise DroneAgentError("a sense id is required")
        ident = attachment_id.strip()[:80]
        with self._lock:
            state = self._load_locked()
            record = self._record_locked(state, drone["id"])
            if record is None:
                return False
            attachments = record.get("attachments") or []
            kept = [
                item
                for item in attachments
                if isinstance(item, dict) and item.get("id") != ident
            ]
            if len(kept) == len(attachments):
                return False
            record["attachments"] = kept
            record["updated_at"] = self._now()
            self._save_locked(state)
            return True

    # -- views and catalog -----------------------------------------------
    @staticmethod
    def _describe_with_record(
        drone: Mapping[str, Any], record: Optional[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        agent = (
            copy.deepcopy(record.get("agent"))
            if record and isinstance(record.get("agent"), dict)
            else None
        )
        attachments = (
            copy.deepcopy(
                [item for item in record.get("attachments") or [] if isinstance(item, dict)]
            )
            if record
            else []
        )
        memories: List[Dict[str, Any]] = []
        if agent and record:
            memories = copy.deepcopy(
                [
                    item
                    for item in record.get("memories") or []
                    if isinstance(item, dict) and item.get("text")
                ]
            )
        hails = (
            copy.deepcopy([item for item in record.get("hails") or [] if isinstance(item, dict)])
            if record
            else []
        )
        return {
            "agent": agent,
            "agent_memory_count": len(memories),
            "memories": memories,
            "unreviewed_memories": len(
                [item for item in memories if not item.get("reviewed", True)]
            ),
            "hails": hails,
            "attachments": attachments,
            "attachment_suggestions": suggest_attachments(drone, attachments),
        }

    def views(self, drones: Sequence[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """Return agent, senses, and suggestions for each drone for the page."""
        result: Dict[str, Dict[str, Any]] = {}
        try:
            with self._lock:
                state = self._load_locked()
        except DroneAgentError:
            state = self._empty_state()
        for drone in drones:
            if not isinstance(drone, Mapping) or not drone.get("id"):
                continue
            ident = str(drone["id"])
            record = state["agents"].get(ident)
            result[ident] = self._describe_with_record(drone, record)
        return result

    @staticmethod
    def catalog() -> Dict[str, Any]:
        return {
            "styles": list(AGENT_STYLES),
            "kinds": list(ATTACHMENT_KINDS),
            "guides": copy.deepcopy(ATTACHMENT_GUIDES),
            "presets": [dict(item) for item in SENSE_PRESETS],
            "min_obstacle_clearance_m": MIN_OBSTACLE_CLEARANCE_M,
            "max_hails": MAX_HAILS,
        }


__all__ = [
    "DroneAgentError",
    "DroneAgents",
    "ATTACHMENT_GUIDES",
    "ATTACHMENT_KINDS",
    "AGENT_STYLES",
    "MIN_OBSTACLE_CLEARANCE_M",
    "MAX_HAILS",
    "SENSE_PRESETS",
    "normalize_surroundings",
    "surroundings_summary",
    "suggest_attachments",
]
