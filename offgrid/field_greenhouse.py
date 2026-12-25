"""Greenhouse Autopilot Lite: local vent, fan and water decisions with a frost alarm.

This is a small local helper for one greenhouse.  It reads a temperature and a
soil moisture point from the normal OffGrid device registry
(``.offgrid/devices.json``) or accepts a manual reading, keeps the latest value
for each zone, and compares it with the settings you entered.

Honest limits, stated plainly:

* This is a helper, not a safety-rated controller.  It never controls mains
  electricity and it does not start, stop or guard real hardware by itself.
  An action is recorded as a decision.  A caller may pass one local actuator
  callback to try a low-voltage vent, fan or valve; no real hardware has been
  tested or is claimed.
* OffGrid ships no automatic vent, fan or water thresholds.  A threshold is
  used only after you set it, using the number from your crop guide or
  equipment manual.  Until then the matching action is blocked with a reason.
* The frost warning (5 C, 41 F) and frost danger (2 C, 36 F) defaults are
  conservative OffGrid defaults that warn before freezing.  They are not a
  manufacturer limit and can be changed, as long as danger is below warning.
* Automatic action is off by default.  A manual override pauses it at any
  time.  A frost alarm pauses automatic water, vent and fan actions.
* Every alert and action carries the hazard why, how to recognize it, the safe
  procedure, a stop-and-get-help line and official sources.
* Never use an unvented fuel-burning heater in a greenhouse: it can produce
  carbon monoxide, an invisible, odorless gas that can kill.  Pesticides need
  label directions and good ventilation.
* Readings come from manual entries or the built-in device simulator only.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "greenhouse.json"
SCHEMA_VERSION = 1

# Conservative OffGrid defaults: warn at 5 C (41 F) and call freeze danger at
# 2 C (36 F).  Water freezes at 0 C (32 F), so both warn earlier on purpose.
FROST_WARNING_C = 5.0
FROST_CRITICAL_C = 2.0

LEVEL_RANK = {"none": 0, "notice": 1, "warning": 2, "critical": 3}

SOURCE_IDS: Tuple[str, ...] = (
    "nws-cold",
    "nws-cold-during",
    "cdc-co",
    "cpsc-generator",
    "uf-ifas-greenhouse-heating",
    "epa-pesticides-iaq",
)

ACTION_LABELS = {
    "vent_open": "Vent open",
    "fan_on": "Fan on",
    "water_on": "Water on",
}

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class GreenhouseError(ValueError):
    """A greenhouse setting, reading or command was not valid."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _slug(value: Any, label: str) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9_.-]+", "-", text).strip("-.")
    if not text or not _SLUG_RE.match(text) or ".." in text:
        raise GreenhouseError(
            f"{label} must be a short name using letters, digits, '.', '-' or '_'"
        )
    return text


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise GreenhouseError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise GreenhouseError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise GreenhouseError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def _optional_number(
    value: Any, label: str, minimum: float, maximum: float
) -> Optional[float]:
    if value is None:
        return None
    return _number(value, label, minimum, maximum)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "on", "true", "yes")


def _parse_on_off(value: Any, label: str) -> bool:
    text = str(value or "").strip().lower()
    if text == "on":
        return True
    if text == "off":
        return False
    raise GreenhouseError(f"use on or off for {label}")


def _parse_date(value: Any, label: str) -> date:
    text = str(value or "").strip()
    if not _DATE_RE.match(text):
        raise GreenhouseError(f"{label} must be a date in YYYY-MM-DD form")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise GreenhouseError(f"{label} must be a real date in YYYY-MM-DD form") from None


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "autopilot": False,
        "override": False,
        "zones": {},
        "crops": [],
    }


def _zone_default() -> Dict[str, Any]:
    return {
        "device": "",
        "temperature_point": "",
        "moisture_point": "",
        "vent_open_c": None,
        "fan_on_c": None,
        "water_below_pct": None,
        "frost_warning_c": FROST_WARNING_C,
        "frost_critical_c": FROST_CRITICAL_C,
        "reading": None,
        "alert_level": "none",
    }


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    state["autopilot"] = _as_bool(raw.get("autopilot"))
    state["override"] = _as_bool(raw.get("override"))
    zones = raw.get("zones")
    if isinstance(zones, Mapping):
        for name, zone in zones.items():
            if not isinstance(zone, Mapping):
                continue
            key = str(name)
            clean = _zone_default()
            for field in clean:
                if field in zone:
                    clean[field] = zone[field]
            clean["device"] = _clean(clean.get("device"), 80)
            clean["temperature_point"] = _clean(clean.get("temperature_point"), 80)
            clean["moisture_point"] = _clean(clean.get("moisture_point"), 80)
            if clean.get("alert_level") not in LEVEL_RANK:
                clean["alert_level"] = "none"
            state["zones"][key] = clean
    crops = raw.get("crops")
    if isinstance(crops, list):
        for crop in crops[:500]:
            if isinstance(crop, Mapping):
                state["crops"].append(dict(crop))
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise GreenhouseError("the greenhouse state path is not safe to write")
    payload = dict(state)
    payload["version"] = SCHEMA_VERSION
    write_private_json(
        root,
        path,
        payload,
        error_cls=GreenhouseError,
        invalid_message="the greenhouse state path is not safe to write",
        failure_prefix="the greenhouse state could not be saved",
    )


def _log(root: Path, category: str, title: str, detail: str, **meta: Any) -> None:
    try:
        log_record(root, category, "greenhouse", title, detail, meta=meta)
    except FieldLogError:
        pass


def _device_config() -> Any:
    from types import SimpleNamespace

    return SimpleNamespace(
        devices_file=".offgrid/devices.json",
        device_policy="",
        device_timeout=2,
        allow_dangerous_devices=False,
        devices_audit=".offgrid/devices-audit.jsonl",
    )


def _load_devices(root: Path) -> Tuple[Any, str]:
    from .devices import DeviceManager

    try:
        manager = DeviceManager(root, _device_config())
    except Exception as exc:  # noqa: BLE001 - a missing registry is never a pass
        return None, str(exc)
    if not manager.devices:
        return None, "no devices are set up in .offgrid/devices.json"
    return manager, ""


def _read_point(manager: Any, device: str, point: str) -> Tuple[Optional[float], str]:
    if not point:
        return None, ""
    from .devices import DeviceError  # noqa: F401 - import check mirrors guardian

    try:
        reading = manager.read(device, point)[0]
    except Exception as exc:  # noqa: BLE001 - an unknown reading is never a pass
        return None, str(exc)
    if not getattr(reading, "ok", False):
        return None, str(getattr(reading, "detail", "") or "no answer")
    value = reading.value
    if isinstance(value, bool):
        return None, "the sensor returned yes or no, not a number"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None, "the sensor returned text, not a number"
    if number != number:
        return None, "the sensor returned an invalid number"
    return number, ""


# ---------------------------------------------------------------------------
# safety explanations
# ---------------------------------------------------------------------------
def heater_safety_note() -> Dict[str, Any]:
    """Plain carbon-monoxide guidance for any greenhouse heater."""
    return {
        "id": "heater-carbon-monoxide",
        "level": "notice",
        "title": "Never use an unvented fuel heater in a greenhouse",
        "why": (
            "Gas, oil, propane and charcoal heaters can make carbon monoxide, an "
            "invisible, odorless gas that can kill people and animals. Unvented "
            "or poorly vented heaters also release gases that harm plants."
        ),
        "recognize": (
            "Headache, dizziness, nausea, weakness or confusion; pets or people "
            "feeling sick inside; soot, smoke or a fuel smell; a heater with no "
            "vent pipe to the outside; plants wilting or leaves turning pale "
            "near a heater."
        ),
        "safe_procedure": (
            "Use a heater listed for greenhouse use and vent its exhaust to the "
            "outside, with enough fresh air for combustion. Keep a working "
            "carbon-monoxide alarm. Never run a generator, charcoal grill or "
            "camp stove in the greenhouse or an attached shed."
        ),
        "stop_and_get_help": (
            "If anyone feels dizzy, sick or very sleepy, or you smell gas or "
            "smoke, get everyone into fresh air, call local emergency services, "
            "and do not go back inside until responders say it is safe."
        ),
        "sources": source_records(
            ["cdc-co", "cpsc-generator", "uf-ifas-greenhouse-heating"]
        ),
    }


def pesticide_safety_note() -> Dict[str, Any]:
    """Plain ventilation guidance for pesticides and other chemicals."""
    return {
        "id": "pesticide-ventilation",
        "level": "notice",
        "title": "Pesticides and chemicals need label directions and fresh air",
        "why": (
            "Pesticide sprays, vapors and dusts can irritate eyes, skin and lungs, "
            "and some can make people or plants sick in a closed greenhouse."
        ),
        "recognize": (
            "A chemical smell, coughing, watery eyes, headache or dizziness "
            "after spraying or mixing; leftovers in unlabelled bottles; a closed "
            "greenhouse right after a spray."
        ),
        "safe_procedure": (
            "Read the label and use it exactly as written. Mix or dilute outdoors "
            "or in a well-ventilated place, apply only the listed amount, keep "
            "people and pets out, open vents or fans, and ventilate well after "
            "use. Store chemicals in their labelled containers, away from food "
            "and water."
        ),
        "stop_and_get_help": (
            "If someone has trouble breathing, chest pain, or a severe skin or "
            "eye reaction, move to fresh air, rinse skin or eyes with water, call "
            "local emergency services or a poison control center, and bring the "
            "product label if you can do so safely."
        ),
        "sources": source_records(["epa-pesticides-iaq"]),
    }


def _frost_alert(zone: str, temp: float, level: str, threshold: float) -> Dict[str, Any]:
    critical = level == "critical"
    title = "Frost danger" if critical else "Frost warning"
    why = (
        f"Temperature is at or below {threshold:g} C in zone {zone}. Cold can "
        "freeze plants, hoses and water lines. This frost setting is a "
        "conservative OffGrid default earlier than 32 F (0 C), not a "
        "manufacturer limit."
    )
    return {
        "id": "frost-danger" if critical else "frost-warning",
        "level": level,
        "title": title,
        "why": why,
        "recognize": (
            f"The temperature reading is {temp:g} C. Frost can form on glass, "
            "leaves, hoses and puddles; water freezes at 0 C (32 F). Plants may "
            "look limp, dark or glassy."
        ),
        "safe_procedure": (
            "Close vents, protect or harvest tender crops, bring pots inside, "
            "disconnect hoses, and keep an eye on plants and pipes. If you use a "
            "heater, confirm its exhaust is vented outdoors and never use an "
            "unvented fuel heater inside the greenhouse. Do not rub frozen "
            "plants or use a flame to thaw anything."
        ),
        "stop_and_get_help": (
            "If a heater smells of gas or smoke, or anyone feels dizzy, sick or "
            "confused, get into fresh air, call local emergency services and do "
            "not go back inside. For a person with frostbite or hypothermia, get "
            "them warm slowly with warm, not hot, water or blankets and call "
            "local emergency services for severe signs."
        ),
        "sources": source_records(
            [
                "nws-cold",
                "nws-cold-during",
                "cdc-co",
                "cpsc-generator",
                "uf-ifas-greenhouse-heating",
            ]
        ),
    }


def _reading_alert(kind: str) -> Dict[str, Any]:
    if kind == "temperature":
        return {
            "id": "temperature-unknown",
            "level": "notice",
            "title": "Temperature reading is unknown",
            "why": (
                "Without a temperature reading OffGrid cannot check the frost "
                "alarm or the vent and fan settings. Unknown is never shown as "
                "all clear."
            ),
            "recognize": (
                "No temperature value is saved, or the sensor did not answer. "
                "Look at the greenhouse thermometer and the sensor wiring."
            ),
            "safe_procedure": (
                "Read the thermometer in the greenhouse and save it with "
                "offgrid greenhouse reading --zone ZONE --temp-c VALUE. Check "
                "that the sensor is connected and awake. Keep your own frost "
                "protection in place."
            ),
            "stop_and_get_help": (
                "If a heater smells of gas or smoke, or anyone feels dizzy or "
                "sick, get into fresh air and call local emergency services."
            ),
            "sources": source_records(["nws-cold", "cdc-co"]),
        }
    if kind == "moisture":
        return {
            "id": "moisture-unknown",
            "level": "notice",
            "title": "Moisture reading is unknown",
            "why": (
                "Without a soil moisture reading OffGrid cannot check the "
                "watering setting. Unknown is never shown as all clear."
            ),
            "recognize": (
                "No moisture value is saved, or the sensor did not answer. "
                "Check the soil by hand and the sensor wiring."
            ),
            "safe_procedure": (
                "Check the soil at root depth, then save the reading with "
                "offgrid greenhouse reading --zone ZONE --moisture-pct VALUE, "
                "or run offgrid greenhouse sample."
            ),
            "stop_and_get_help": (
                "If water reaches outlets, lights or a heater, do not touch it; "
                "turn off power at the breaker only if you can do so safely, and "
                "call local emergency services if anyone is shocked or hurt."
            ),
            "sources": source_records(
                ["uf-ifas-greenhouse-heating", "epa-pesticides-iaq"]
            ),
        }
    return {
        "id": "readings-unknown",
        "level": "notice",
        "title": "No readings are saved for this zone yet",
        "why": (
            "OffGrid has no temperature or moisture value for this zone, so it "
            "cannot check frost, vent, fan or water settings. Unknown is never "
            "shown as all clear."
        ),
        "recognize": (
            "The zone has just been set up, or the saved reading is missing or "
            "unreadable."
        ),
        "safe_procedure": (
            "Read the greenhouse thermometer and soil by hand, then save the "
            "values with offgrid greenhouse reading or run offgrid greenhouse "
            "sample when the sensors are connected. Keep your own frost "
            "protection in place."
        ),
        "stop_and_get_help": (
            "If a heater smells of gas or smoke, or anyone feels dizzy or sick, "
            "get into fresh air and call local emergency services. If plants or "
            "pipes are already frozen, protect yourself first."
        ),
        "sources": source_records(
            ["nws-cold", "cdc-co", "uf-ifas-greenhouse-heating"]
        ),
    }


def _action_safety(
    action_id: str, zone: str, value: float, threshold: float
) -> Dict[str, Any]:
    if action_id == "vent_open":
        return {
            "why": (
                "Opening the vent lets hot, humid air out of zone "
                f"{zone}. Too little airflow can overheat plants; too much cold "
                "air can chill them."
            ),
            "recognize": (
                f"Temperature is {value:g} C, at or above your vent-open setting "
                f"of {threshold:g} C. The greenhouse may feel hot and humid, and "
                "condensation may show on the glass."
            ),
            "safe_procedure": (
                "Open the vent a little first, confirm it moves freely and is "
                "not blocked, then watch the temperature and the plants. Keep "
                "heater exhaust vented outside and never use an unvented fuel "
                "heater."
            ),
            "stop_and_get_help": (
                "If anyone feels dizzy, sick or confused, or you smell gas or "
                "smoke, leave the greenhouse, get fresh air, and call local "
                "emergency services."
            ),
            "sources": source_records(
                ["uf-ifas-greenhouse-heating", "cdc-co", "cpsc-generator"]
            ),
        }
    if action_id == "fan_on":
        return {
            "why": (
                "A fan moves air and helps even out heat and humidity in zone "
                f"{zone}, which can reduce heat stress on plants."
            ),
            "recognize": (
                f"Temperature is {value:g} C, at or above your fan-on setting of "
                f"{threshold:g} C. Air may feel still, and the glass or leaves "
                "may be hot to the touch."
            ),
            "safe_procedure": (
                "Turn the fan on at a safe speed, confirm it is mounted away from "
                "water spray and loose material, and check that cords and "
                "outlets stay dry. Confirm the vent path is clear."
            ),
            "stop_and_get_help": (
                "If a cord or outlet is wet, sparking or hot, do not touch it; "
                "turn off power at the breaker only if you can do so safely, and "
                "call local emergency services for fire, smoke or a shock."
            ),
            "sources": source_records(
                ["uf-ifas-greenhouse-heating", "epa-pesticides-iaq"]
            ),
        }
    return {
        "why": (
            "Low soil moisture can stress plants in zone "
            f"{zone}. Overwatering can waterlog roots, so OffGrid waters only to "
            "your own setting and checks again."
        ),
        "recognize": (
            f"Moisture is {value:g} percent, at or below your watering setting "
            f"of {threshold:g} percent. The soil may look pale or pull away from "
            "pot edges, and leaves may droop."
        ),
        "safe_procedure": (
            "Water slowly at the base so leaves stay dry, confirm drainage is "
            "clear, and use clean water. Start with a short run and check the "
            "soil again. Never water toward outlets, lights or heaters."
        ),
        "stop_and_get_help": (
            "If water reaches outlets, lights or a heater, do not touch it; turn "
            "off power at the breaker only if you can do so safely, and call "
            "local emergency services if anyone is shocked or hurt."
        ),
        "sources": source_records(
            ["uf-ifas-greenhouse-heating", "epa-pesticides-iaq"]
        ),
    }


# ---------------------------------------------------------------------------
# greenhouse state and decisions
# ---------------------------------------------------------------------------
class Greenhouse:
    """Local greenhouse zones, frost alarm, autopilot decisions and crops."""

    def __init__(
        self,
        root: Any,
        *,
        manager: Any = None,
        actuator: Optional[Callable[..., Any]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.root = Path(root).expanduser()
        self.manager = manager
        self.actuator = actuator
        self.clock = clock
        self._state = _load_state(self.root)

    # -- internals --------------------------------------------------------
    def _zone(self, zone: Any) -> Tuple[str, Dict[str, Any]]:
        name = _slug(zone, "zone")
        entry = self._state["zones"].get(name)
        if not isinstance(entry, dict):
            raise GreenhouseError(
                f"zone '{name}' is not set up. Run: offgrid greenhouse setup --zone {name}"
            )
        return name, entry

    def _save(self) -> None:
        self._state["updated_at"] = utc_stamp(self.clock)
        _save_state(self.root, self._state)

    def _crop_list(self) -> List[Dict[str, Any]]:
        crops = self._state.get("crops")
        if not isinstance(crops, list):
            crops = []
            self._state["crops"] = crops
        return crops

    # -- setup and settings ----------------------------------------------
    def setup_zone(
        self,
        zone: Any,
        *,
        device: str = "",
        temperature_point: str = "",
        moisture_point: str = "",
        vent_open_c: Optional[float] = None,
        fan_on_c: Optional[float] = None,
        water_below_pct: Optional[float] = None,
        frost_warning_c: float = FROST_WARNING_C,
        frost_critical_c: float = FROST_CRITICAL_C,
    ) -> Dict[str, Any]:
        """Save one zone.  Only the thresholds you give are stored."""
        name = _slug(zone, "zone")
        clean_device = _clean(device, 80)
        temp_point = _clean(temperature_point, 80)
        moisture_point_clean = _clean(moisture_point, 80)
        if (temp_point or moisture_point_clean) and not clean_device:
            raise GreenhouseError(
                "choose a device when you set a temperature or moisture point"
            )
        warning = _number(frost_warning_c, "frost warning temperature", -40.0, 20.0)
        critical = _number(frost_critical_c, "frost danger temperature", -40.0, 20.0)
        if critical >= warning:
            raise GreenhouseError(
                "the frost danger temperature must be lower than the frost warning temperature"
            )
        existing = self._state["zones"].get(name)
        if isinstance(existing, Mapping):
            entry = dict(_zone_default())
            entry.update(existing)
        else:
            entry = _zone_default()
        entry["device"] = clean_device
        entry["temperature_point"] = temp_point
        entry["moisture_point"] = moisture_point_clean
        new_vent = _optional_number(vent_open_c, "vent-open temperature", -20.0, 70.0)
        new_fan = _optional_number(fan_on_c, "fan-on temperature", -20.0, 70.0)
        new_water = _optional_number(water_below_pct, "watering moisture", 0.0, 100.0)
        # On an update, omitted thresholds stay as saved; a new zone starts
        # with no automatic thresholds at all.
        entry["vent_open_c"] = (
            new_vent if new_vent is not None else entry.get("vent_open_c")
        )
        entry["fan_on_c"] = new_fan if new_fan is not None else entry.get("fan_on_c")
        entry["water_below_pct"] = (
            new_water if new_water is not None else entry.get("water_below_pct")
        )
        entry["frost_warning_c"] = warning
        entry["frost_critical_c"] = critical
        entry.setdefault("reading", None)
        entry.setdefault("alert_level", "none")
        self._state["zones"][name] = entry
        self._save()
        return {"zone": name, **entry}

    def set_autopilot(self, on: bool) -> Dict[str, Any]:
        self._state["autopilot"] = bool(on)
        self._save()
        _log(
            self.root,
            "decision",
            "Autopilot turned " + ("on" if on else "off"),
            "Automatic greenhouse decisions are "
            + ("allowed when no override or frost alarm is active." if on else "suggestions only."),
        )
        return self.status()

    def set_override(self, on: bool) -> Dict[str, Any]:
        self._state["override"] = bool(on)
        self._save()
        _log(
            self.root,
            "decision",
            "Manual override turned " + ("on" if on else "off"),
            "Automatic greenhouse actions are paused." if on else "Automatic greenhouse actions are allowed again.",
        )
        return self.status()

    def set_reading(
        self,
        zone: Any,
        *,
        temp_c: Optional[float] = None,
        moisture_pct: Optional[float] = None,
        clock: Optional[Callable[[], float]] = None,
        source: str = "manual",
    ) -> Dict[str, Any]:
        """Save one manual reading.  Omitted values are stored as unknown."""
        name, entry = self._zone(zone)
        temp = _optional_number(temp_c, "temperature", -60.0, 80.0)
        moisture = _optional_number(moisture_pct, "moisture", 0.0, 100.0)
        if temp is None and moisture is None:
            raise GreenhouseError("give --temp-c, --moisture-pct, or both")
        reading = {
            "temp_c": temp,
            "moisture_pct": moisture,
            "at": utc_stamp(clock or self.clock),
            "source": _clean(source, 40) or "manual",
        }
        entry["reading"] = reading
        self._save()
        return {"zone": name, "reading": reading}

    def sample(
        self,
        zone: Any,
        *,
        manager: Any = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> Dict[str, Any]:
        """Read the zone's configured sensor points from the device registry."""
        name, entry = self._zone(zone)
        temp_point = str(entry.get("temperature_point") or "")
        moisture_point = str(entry.get("moisture_point") or "")
        if not temp_point and not moisture_point:
            raise GreenhouseError(
                "this zone has no sensor points. Use: offgrid greenhouse reading "
                f"--zone {name} --temp-c VALUE --moisture-pct VALUE"
            )
        device = str(entry.get("device") or "")
        if not device:
            raise GreenhouseError("this zone has no device set")
        active = manager or self.manager
        unknown: List[str] = []
        if active is None:
            active, message = _load_devices(self.root)
            if active is None:
                raise GreenhouseError(message or "no device manager is available")
        temp = None
        moisture = None
        if temp_point:
            temp, reason = _read_point(active, device, temp_point)
            if temp is None and reason:
                unknown.append(f"temperature ({reason})")
        if moisture_point:
            moisture, reason = _read_point(active, device, moisture_point)
            if moisture is None and reason:
                unknown.append(f"moisture ({reason})")
        reading = {
            "temp_c": temp,
            "moisture_pct": moisture,
            "at": utc_stamp(clock or self.clock),
            "source": "device",
        }
        entry["reading"] = reading
        self._save()
        return {"zone": name, "reading": reading, "unknown": unknown}

    def evaluate(
        self,
        zone: Any,
        *,
        clock: Optional[Callable[[], float]] = None,
    ) -> Dict[str, Any]:
        """Check frost and threshold rules and decide whether an action is allowed."""
        name, entry = self._zone(zone)
        reading = entry.get("reading") if isinstance(entry.get("reading"), Mapping) else {}
        temp = reading.get("temp_c") if isinstance(reading, Mapping) else None
        moisture = reading.get("moisture_pct") if isinstance(reading, Mapping) else None
        if isinstance(temp, bool) or not isinstance(temp, (int, float)):
            temp = None
        if isinstance(moisture, bool) or not isinstance(moisture, (int, float)):
            moisture = None
        temp_value = float(temp) if temp is not None else None
        moisture_value = float(moisture) if moisture is not None else None

        alerts: List[Dict[str, Any]] = []
        level = "none"
        if temp_value is None and moisture_value is None:
            alerts.append(_reading_alert("all"))
        elif temp_value is None:
            alerts.append(_reading_alert("temperature"))
        elif moisture_value is None:
            alerts.append(_reading_alert("moisture"))

        frost_hold = False
        if temp_value is not None:
            warning_c = _number(
                entry.get("frost_warning_c", FROST_WARNING_C),
                "frost warning temperature",
                -40.0,
                20.0,
            )
            critical_c = _number(
                entry.get("frost_critical_c", FROST_CRITICAL_C),
                "frost danger temperature",
                -40.0,
                20.0,
            )
            if temp_value <= critical_c:
                alerts.append(_frost_alert(name, temp_value, "critical", critical_c))
                frost_hold = True
            elif temp_value <= warning_c:
                alerts.append(_frost_alert(name, temp_value, "warning", warning_c))
                frost_hold = True

        for alert in alerts:
            if LEVEL_RANK.get(alert["level"], 0) > LEVEL_RANK.get(level, 0):
                level = alert["level"]

        autopilot = bool(self._state.get("autopilot"))
        override = bool(self._state.get("override"))
        actions: List[Dict[str, Any]] = []

        vent_threshold = entry.get("vent_open_c")
        fan_threshold = entry.get("fan_on_c")
        water_threshold = entry.get("water_below_pct")

        specs: Sequence[Tuple[str, Optional[Any], Optional[float], str, float]] = (
            ("vent_open", vent_threshold, temp_value, "temperature", 0.0),
            ("fan_on", fan_threshold, temp_value, "temperature", 0.0),
            ("water_on", water_threshold, moisture_value, "moisture", 100.0),
        )
        for action_id, raw_threshold, value, kind, fallback in specs:
            label = ACTION_LABELS[action_id]
            action: Dict[str, Any] = {
                "id": action_id,
                "label": label,
                "wanted": False,
                "allowed": False,
                "reason": "",
                "actuated": False,
            }
            if raw_threshold is None:
                flag = {
                    "vent_open": "--vent-open-c",
                    "fan_on": "--fan-on-c",
                    "water_on": "--water-below-pct",
                }[action_id]
                action["reason"] = (
                    f"No {label.lower()} threshold is set. Set {flag} from your "
                    "crop guide or manual before OffGrid can suggest this action."
                )
                actions.append(action)
                continue
            try:
                threshold = float(raw_threshold)
            except (TypeError, ValueError):
                action["reason"] = (
                    f"The saved {label.lower()} threshold is unreadable. Set it "
                    "again with setup."
                )
                actions.append(action)
                continue
            if value is None:
                action["reason"] = (
                    f"The {kind} reading is unknown, so OffGrid will not move the "
                    f"{label.lower()}."
                )
                actions.append(action)
                continue
            if action_id == "water_on":
                wanted = value <= threshold
                compare = "at or below"
            else:
                wanted = value >= threshold
                compare = "at or above"
            action["wanted"] = bool(wanted)
            if not wanted:
                action["reason"] = (
                    f"The {kind} reading is {value:g}, not at the "
                    f"{label.lower()} setting of {threshold:g}. No action is needed."
                )
                actions.append(action)
                continue
            action.update(_action_safety(action_id, name, value, threshold))
            if frost_hold:
                action["reason"] = (
                    "A frost alarm is active. Automatic water, vent and fan "
                    "actions are paused so plants and lines are not exposed to "
                    "cold."
                )
                actions.append(action)
                continue
            if not autopilot:
                action["reason"] = (
                    f"The {kind} reading is {value:g}, {compare} your "
                    f"{label.lower()} setting of {threshold:g}. Autopilot is off, "
                    "so this is a suggestion only."
                )
                actions.append(action)
                continue
            if override:
                action["reason"] = (
                    "Manual override is on. Automatic greenhouse actions are paused."
                )
                actions.append(action)
                continue
            action["allowed"] = True
            action["reason"] = (
                f"The {kind} reading is {value:g}, {compare} your "
                f"{label.lower()} setting of {threshold:g}."
            )
            if self.actuator is not None:
                try:
                    outcome = self.actuator(name, action_id, True)
                    if outcome is False:
                        raise RuntimeError("the local actuator reported that it did not move")
                    action["actuated"] = True
                    if isinstance(outcome, str) and outcome.strip():
                        action["actuator_message"] = _clean(outcome, 160)
                except Exception as exc:  # noqa: BLE001 - a failed move is said plainly
                    action["allowed"] = False
                    action["actuated"] = False
                    action["reason"] = (
                        f"The {label.lower()} action was allowed, but the local "
                        f"actuator failed: {exc}. Check the vent, fan or valve by "
                        "hand."
                    )
                    _log(
                        self.root,
                        "decision",
                        f"Automatic {label.lower()} failed in zone {name}",
                        action["reason"],
                        zone=name,
                        action=action_id,
                    )
            if action["allowed"]:
                _log(
                    self.root,
                    "action",
                    f"{label} for zone {name}",
                    action["reason"],
                    zone=name,
                    action=action_id,
                    actuated=action["actuated"],
                )
            actions.append(action)

        previous_level = str(entry.get("alert_level") or "none")
        if previous_level not in LEVEL_RANK:
            previous_level = "none"
        if LEVEL_RANK.get(level, 0) > LEVEL_RANK.get(previous_level, 0) and level in (
            "warning",
            "critical",
        ):
            top = alerts[0] if alerts else {}
            for alert in alerts:
                if LEVEL_RANK.get(alert["level"], 0) == LEVEL_RANK.get(level, 0):
                    top = alert
                    break
            if top:
                _log(
                    self.root,
                    "alert",
                    str(top.get("title") or "Greenhouse alert"),
                    str(top.get("why") or ""),
                    zone=name,
                    level=level,
                )
        elif previous_level in ("warning", "critical") and level == "none":
            _log(
                self.root,
                "action",
                f"Greenhouse condition improved in zone {name}",
                "No frost alert is active now.",
                zone=name,
            )
        if previous_level != level:
            entry["alert_level"] = level
            self._save()

        return {
            "zone": name,
            "alert_level": level,
            "alerts": alerts,
            "actions": actions,
            "autopilot": autopilot,
            "override": override,
            "reading": dict(reading) if isinstance(reading, Mapping) else {},
            "readings_known": temp_value is not None or moisture_value is not None,
            "all_clear": level == "none",
            "heater_safety": heater_safety_note(),
            "pesticide_safety": pesticide_safety_note(),
            "note": (
                "Actions are local decisions and optional local callback calls "
                "only. OffGrid never controls mains electricity or real hardware "
                "by itself. Frost defaults are conservative OffGrid settings, "
                "not a manufacturer limit."
            ),
            "sources": source_records(SOURCE_IDS),
        }

    # -- crops ------------------------------------------------------------
    def add_crop(
        self,
        name: Any,
        sow_date: Any,
        *,
        days_to_harvest: Optional[int] = None,
        notes: str = "",
    ) -> Dict[str, Any]:
        """Add a planting.  Days to harvest comes only from you (seed packet)."""
        clean_name = _clean(name, 80)
        if not clean_name:
            raise GreenhouseError("crop name cannot be empty")
        sow = _parse_date(sow_date, "sow date")
        days: Optional[int] = None
        if days_to_harvest is not None:
            if isinstance(days_to_harvest, bool):
                raise GreenhouseError("days to harvest must be a whole number")
            try:
                days = int(days_to_harvest)
            except (TypeError, ValueError):
                raise GreenhouseError("days to harvest must be a whole number") from None
            if days < 1 or days > 3650:
                raise GreenhouseError("days to harvest must be between 1 and 3650")
        crops = self._crop_list()
        crop_id = f"{_slug(clean_name, 'crop name')}-{sow.isoformat()}"
        for existing in crops:
            if (
                isinstance(existing, Mapping)
                and existing.get("id") == crop_id
                and not existing.get("done")
            ):
                raise GreenhouseError(
                    "a crop with that name and sow date is already saved"
                )
        entry = {
            "id": crop_id,
            "name": clean_name,
            "sow_date": sow.isoformat(),
            "days_to_harvest": days,
            "notes": _clean(notes, 300),
            "done": False,
            "done_at": "",
        }
        crops.append(entry)
        self._save()
        return dict(entry)

    def list_crops(self, *, include_done: bool = False) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for crop in self._crop_list():
            if not isinstance(crop, Mapping):
                continue
            if crop.get("done") and not include_done:
                continue
            out.append(dict(crop))
        out.sort(key=lambda item: (str(item.get("sow_date") or ""), str(item.get("name") or "")))
        return out

    def done_crop(self, name: Any) -> List[Dict[str, Any]]:
        clean = _clean(name, 80)
        if not clean:
            raise GreenhouseError("crop name cannot be empty")
        wanted = clean.casefold()
        matched: List[Dict[str, Any]] = []
        for crop in self._crop_list():
            if not isinstance(crop, dict) or crop.get("done"):
                continue
            if str(crop.get("name") or "").casefold() == wanted or crop.get("id") == clean:
                crop["done"] = True
                crop["done_at"] = utc_stamp(self.clock)
                matched.append(dict(crop))
        if not matched:
            raise GreenhouseError(f"no active crop named '{clean}' was found")
        self._save()
        return matched

    def calendar(self, today: Any = None) -> List[Dict[str, Any]]:
        """List active crops in date order.  No harvest days are invented."""
        if today is None:
            if self.clock is not None:
                try:
                    today_date = datetime.fromtimestamp(float(self.clock())).date()
                except (TypeError, ValueError, OSError, OverflowError):
                    today_date = date.today()
            else:
                today_date = date.today()
        elif isinstance(today, datetime):
            today_date = today.date()
        elif isinstance(today, date):
            today_date = today
        else:
            today_date = _parse_date(today, "today")
        rows: List[Dict[str, Any]] = []
        for crop in self.list_crops(include_done=False):
            try:
                sow = date.fromisoformat(str(crop.get("sow_date") or ""))
            except ValueError:
                continue
            days = crop.get("days_to_harvest")
            harvest_date: Optional[date] = None
            if isinstance(days, int) and not isinstance(days, bool) and days > 0:
                harvest_date = date.fromordinal(sow.toordinal() + days)
            if sow > today_date:
                status = "upcoming"
            elif harvest_date is not None and today_date >= harvest_date:
                status = "harvest_due"
            else:
                status = "growing"
            rows.append(
                {
                    "id": crop.get("id"),
                    "name": crop.get("name"),
                    "sow_date": sow.isoformat(),
                    "days_to_harvest": days if harvest_date is not None else None,
                    "harvest_estimate": harvest_date.isoformat() if harvest_date else "",
                    "harvest_date_from": (
                        "your days-to-harvest value" if harvest_date else "not set"
                    ),
                    "days_until_sow": (sow - today_date).days,
                    "days_until_harvest": (
                        (harvest_date - today_date).days if harvest_date else None
                    ),
                    "status": status,
                    "notes": crop.get("notes") or "",
                }
            )
        rows.sort(key=lambda item: (item["sow_date"], str(item["name"])))
        return rows

    # -- status and sources ----------------------------------------------
    def status(self) -> Dict[str, Any]:
        zones: Dict[str, Any] = {}
        for name, entry in sorted(self._state["zones"].items()):
            zones[name] = {
                "device": entry.get("device") or "",
                "temperature_point": entry.get("temperature_point") or "",
                "moisture_point": entry.get("moisture_point") or "",
                "vent_open_c": entry.get("vent_open_c"),
                "fan_on_c": entry.get("fan_on_c"),
                "water_below_pct": entry.get("water_below_pct"),
                "frost_warning_c": entry.get("frost_warning_c", FROST_WARNING_C),
                "frost_critical_c": entry.get("frost_critical_c", FROST_CRITICAL_C),
                "reading": entry.get("reading"),
                "alert_level": entry.get("alert_level") or "none",
            }
        crops = self.list_crops(include_done=False)
        return {
            "configured": bool(zones),
            "autopilot": bool(self._state.get("autopilot")),
            "override": bool(self._state.get("override")),
            "zones": zones,
            "crops_active": len(crops),
            "threshold_note": (
                "OffGrid ships no automatic vent, fan or water thresholds. "
                "Unset thresholds block the matching action."
            ),
            "hardware_note": (
                "Readings come from manual entries or the built-in device "
                "simulator only. OffGrid never controls mains electricity, and "
                "no real hardware has been tested."
            ),
            "heater_safety": heater_safety_note(),
            "pesticide_safety": pesticide_safety_note(),
            "sources": source_records(SOURCE_IDS),
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)


# ---------------------------------------------------------------------------
# plain text output
# ---------------------------------------------------------------------------
def _format_sources(sources: Sequence[Mapping[str, Any]]) -> List[str]:
    lines: List[str] = []
    for item in sources:
        lines.append(
            f"  Source: {item.get('publisher')}, {item.get('title')} ({item.get('url')})"
        )
    return lines


def format_zone(zone: Mapping[str, Any]) -> str:
    lines = [
        f"Zone {zone.get('zone') or zone.get('name')}:",
        f"  Device: {zone.get('device') or 'none'} "
        f"(temperature point: {zone.get('temperature_point') or 'none'}, "
        f"moisture point: {zone.get('moisture_point') or 'none'})",
        f"  Vent opens at: {zone.get('vent_open_c') if zone.get('vent_open_c') is not None else 'not set (action blocked)'}",
        f"  Fan starts at: {zone.get('fan_on_c') if zone.get('fan_on_c') is not None else 'not set (action blocked)'}",
        f"  Water below: {zone.get('water_below_pct') if zone.get('water_below_pct') is not None else 'not set (action blocked)'}",
        f"  Frost warning: {zone.get('frost_warning_c', FROST_WARNING_C)} C; "
        f"frost danger: {zone.get('frost_critical_c', FROST_CRITICAL_C)} C "
        "(OffGrid conservative defaults, not a manufacturer limit)",
    ]
    reading = zone.get("reading")
    if isinstance(reading, Mapping) and reading:
        lines.append(
            f"  Last reading: temperature {reading.get('temp_c') if reading.get('temp_c') is not None else 'unknown'} C, "
            f"moisture {reading.get('moisture_pct') if reading.get('moisture_pct') is not None else 'unknown'} percent "
            f"at {reading.get('at') or 'unknown time'} ({reading.get('source') or 'manual'})"
        )
    else:
        lines.append("  Last reading: none saved yet")
    return "\n".join(lines)


def format_evaluate(result: Mapping[str, Any]) -> str:
    lines = [f"Greenhouse zone {result.get('zone')}: alert level {result.get('alert_level')}."]
    lines.append(
        f"Autopilot is {'on' if result.get('autopilot') else 'off'}; "
        f"manual override is {'on' if result.get('override') else 'off'}."
    )
    lines.append(str(result.get("note") or ""))
    alerts = result.get("alerts") or []
    if not alerts:
        lines.append("No frost or reading alert is active.")
    for alert in alerts:
        lines.append("")
        lines.append(f"[{str(alert.get('level', '')).upper()}] {alert.get('title')}")
        lines.append(f"  Why: {alert.get('why')}")
        lines.append(f"  How to recognize it: {alert.get('recognize')}")
        lines.append(f"  Safe procedure: {alert.get('safe_procedure')}")
        lines.append(f"  Stop and get help: {alert.get('stop_and_get_help')}")
        lines.extend(_format_sources(alert.get("sources") or []))
    lines.append("")
    lines.append("Actions:")
    for action in result.get("actions") or []:
        state = "allowed" if action.get("allowed") else "not allowed"
        if action.get("actuated"):
            state = "allowed and sent to the local actuator"
        lines.append(
            f"  - {action.get('label')}: wanted={action.get('wanted')}, "
            f"{state}. {action.get('reason')}"
        )
        if action.get("wanted"):
            if action.get("why"):
                lines.append(f"      Why: {action.get('why')}")
            if action.get("recognize"):
                lines.append(f"      How to recognize it: {action.get('recognize')}")
            if action.get("safe_procedure"):
                lines.append(f"      Safe procedure: {action.get('safe_procedure')}")
            if action.get("stop_and_get_help"):
                lines.append(f"      Stop and get help: {action.get('stop_and_get_help')}")
            for line in _format_sources(action.get("sources") or []):
                lines.append("    " + line)
    heater = result.get("heater_safety")
    if isinstance(heater, Mapping) and heater:
        lines.append("")
        lines.append(f"Heater safety: {heater.get('title')}")
        lines.append(f"  Why: {heater.get('why')}")
        lines.append(f"  How to recognize it: {heater.get('recognize')}")
        lines.append(f"  Safe procedure: {heater.get('safe_procedure')}")
        lines.append(f"  Stop and get help: {heater.get('stop_and_get_help')}")
        lines.extend(_format_sources(heater.get("sources") or []))
    return "\n".join(lines)


def format_status(status: Mapping[str, Any]) -> str:
    lines = [
        "Greenhouse autopilot status:",
        f"  Autopilot: {'on' if status.get('autopilot') else 'off'} (off by default)",
        f"  Manual override: {'on' if status.get('override') else 'off'}",
        f"  Zones: {len(status.get('zones') or {})}",
        f"  Active crops: {status.get('crops_active', 0)}",
    ]
    for name, zone in (status.get("zones") or {}).items():
        data = dict(zone)
        data.setdefault("zone", name)
        lines.append("")
        lines.append(format_zone(data))
    lines.append("")
    lines.append(str(status.get("threshold_note") or ""))
    lines.append(str(status.get("hardware_note") or ""))
    heater = status.get("heater_safety")
    if isinstance(heater, Mapping) and heater:
        lines.append("")
        lines.append(f"Heater safety: {heater.get('title')}")
        lines.append(f"  Why: {heater.get('why')}")
        lines.append(f"  Safe procedure: {heater.get('safe_procedure')}")
        lines.append(f"  Stop and get help: {heater.get('stop_and_get_help')}")
        lines.extend(_format_sources(heater.get("sources") or []))
    return "\n".join(lines)


def format_calendar(rows: Sequence[Mapping[str, Any]]) -> str:
    if not rows:
        return (
            "No active crops are saved. Add one with: offgrid greenhouse crop-add "
            "\"Tomato\" --sow-date 2027-03-15 --days-to-harvest 75"
        )
    lines = ["Crop calendar (harvest dates use only the days you enter):"]
    for row in rows:
        harvest = (
            f"expected harvest {row.get('harvest_estimate')} from {row.get('harvest_date_from')}"
            if row.get("harvest_estimate")
            else "no days-to-harvest value entered"
        )
        lines.append(
            f"  - {row.get('name')}: sow {row.get('sow_date')}, {row.get('status')}, "
            f"{harvest}. {row.get('notes') or ''}".rstrip()
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "setup",
            "reading",
            "sample",
            "evaluate",
            "status",
            "autopilot",
            "override",
            "crop-add",
            "crop-list",
            "crop-done",
            "sources",
        ],
        help="setup, reading, sample, evaluate, status, autopilot, override or crop commands",
    )
    parser.add_argument(
        "name", nargs="?", default="", help="zone or crop name (or on/off for autopilot)"
    )
    parser.add_argument("--zone", default="", help="zone name")
    parser.add_argument("--device", default="", help="device name in .offgrid/devices.json")
    parser.add_argument("--temperature-point", dest="temperature_point", default="", help="temperature point name")
    parser.add_argument("--moisture-point", dest="moisture_point", default="", help="soil moisture point name")
    parser.add_argument("--vent-open-c", dest="vent_open_c", type=float, default=None, help="vent opens at this temperature")
    parser.add_argument("--fan-on-c", dest="fan_on_c", type=float, default=None, help="fan starts at this temperature")
    parser.add_argument("--water-below-pct", dest="water_below_pct", type=float, default=None, help="water below this moisture")
    parser.add_argument("--frost-warning-c", dest="frost_warning_c", type=float, default=FROST_WARNING_C)
    parser.add_argument("--frost-critical-c", dest="frost_critical_c", type=float, default=FROST_CRITICAL_C)
    parser.add_argument("--temp-c", dest="temp_c", type=float, default=None, help="manual temperature reading")
    parser.add_argument("--moisture-pct", dest="moisture_pct", type=float, default=None, help="manual moisture reading")
    parser.add_argument("--sow-date", dest="sow_date", default="", help="crop sow date in YYYY-MM-DD form")
    parser.add_argument("--days-to-harvest", dest="days_to_harvest", type=int, default=None, help="days from your seed packet")
    parser.add_argument("--note", default="", help="short crop note")
    parser.add_argument("--autopilot", choices=["on", "off"], default=None, help="turn autopilot on or off")
    parser.add_argument("--override", choices=["on", "off"], default=None, help="turn manual override on or off")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))

    def show_json(payload: Any) -> None:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))

    try:
        greenhouse = Greenhouse(workspace)
        if action == "setup":
            zone = str(getattr(args, "zone", "") or getattr(args, "name", "") or "").strip()
            if not zone:
                raise GreenhouseError("give a zone name with --zone NAME")
            data = greenhouse.setup_zone(
                zone,
                device=getattr(args, "device", "") or "",
                temperature_point=getattr(args, "temperature_point", "") or "",
                moisture_point=getattr(args, "moisture_point", "") or "",
                vent_open_c=getattr(args, "vent_open_c", None),
                fan_on_c=getattr(args, "fan_on_c", None),
                water_below_pct=getattr(args, "water_below_pct", None),
                frost_warning_c=getattr(args, "frost_warning_c", FROST_WARNING_C),
                frost_critical_c=getattr(args, "frost_critical_c", FROST_CRITICAL_C),
            )
            if as_json:
                show_json(data)
            else:
                print(format_zone(data))
                print("Autopilot is off by default. Unset thresholds block their action.")
            return 0
        if action == "reading":
            zone = str(getattr(args, "zone", "") or getattr(args, "name", "") or "").strip()
            data = greenhouse.set_reading(
                zone,
                temp_c=getattr(args, "temp_c", None),
                moisture_pct=getattr(args, "moisture_pct", None),
            )
            if as_json:
                show_json(data)
            else:
                reading = data["reading"]
                print(
                    f"Saved reading for zone {data['zone']}: temperature "
                    f"{reading['temp_c'] if reading['temp_c'] is not None else 'unknown'} C, "
                    f"moisture {reading['moisture_pct'] if reading['moisture_pct'] is not None else 'unknown'} percent."
                )
            return 0
        if action == "sample":
            zone = str(getattr(args, "zone", "") or getattr(args, "name", "") or "").strip()
            data = greenhouse.sample(zone)
            if as_json:
                show_json(data)
            else:
                reading = data["reading"]
                print(
                    f"Sampled zone {data['zone']}: temperature "
                    f"{reading['temp_c'] if reading['temp_c'] is not None else 'unknown'} C, "
                    f"moisture {reading['moisture_pct'] if reading['moisture_pct'] is not None else 'unknown'} percent."
                )
                if data.get("unknown"):
                    print("Unknown: " + "; ".join(data["unknown"]))
            return 0
        if action == "evaluate":
            zone = str(getattr(args, "zone", "") or getattr(args, "name", "") or "").strip()
            result = greenhouse.evaluate(zone)
            if as_json:
                show_json(result)
            else:
                print(format_evaluate(result))
            return 1 if result.get("alert_level") in ("warning", "critical") else 0
        if action == "status":
            data = greenhouse.status()
            if as_json:
                show_json(data)
            else:
                print(format_status(data))
            return 0
        if action in ("autopilot", "override"):
            value = getattr(args, action, None)
            if not value:
                value = getattr(args, "name", "") or ""
            flag = _parse_on_off(value, action)
            data = (
                greenhouse.set_autopilot(flag)
                if action == "autopilot"
                else greenhouse.set_override(flag)
            )
            if as_json:
                show_json(data)
            else:
                print(
                    f"{'Autopilot' if action == 'autopilot' else 'Manual override'} is now "
                    f"{'on' if flag else 'off'}."
                )
            return 0
        if action == "crop-add":
            name = str(getattr(args, "name", "") or "").strip()
            if not name:
                raise GreenhouseError("give the crop name after crop-add")
            entry = greenhouse.add_crop(
                name,
                getattr(args, "sow_date", "") or "",
                days_to_harvest=getattr(args, "days_to_harvest", None),
                notes=getattr(args, "note", "") or "",
            )
            if as_json:
                show_json(entry)
            else:
                days = (
                    f", harvest about {entry['days_to_harvest']} days after sowing (from your value)"
                    if entry.get("days_to_harvest")
                    else ", no days-to-harvest value entered"
                )
                print(f"Saved crop {entry['name']} (sow {entry['sow_date']}{days}).")
            return 0
        if action == "crop-list":
            rows = greenhouse.calendar()
            if as_json:
                show_json({"crops": rows})
            else:
                print(format_calendar(rows))
            return 0
        if action == "crop-done":
            name = str(getattr(args, "name", "") or "").strip()
            matched = greenhouse.done_crop(name)
            if as_json:
                show_json({"done": matched})
            else:
                print(f"Marked {len(matched)} crop(s) done: {', '.join(str(m.get('name')) for m in matched)}.")
            return 0
        if action == "sources":
            rows = greenhouse.sources()
            if as_json:
                show_json({"sources": rows})
            else:
                for item in rows:
                    print(f"- {item['publisher']}, {item['title']} ({item['url']})")
                    print(f"  Supports: {item['supports']}")
            return 0
        raise GreenhouseError(f"unknown greenhouse action: {action}")
    except (GreenhouseError, OSError) as exc:
        print(f"Greenhouse could not finish: {exc}")
        return 2


__all__ = [
    "FROST_CRITICAL_C",
    "FROST_WARNING_C",
    "Greenhouse",
    "GreenhouseError",
    "SOURCE_IDS",
    "add_arguments",
    "format_calendar",
    "format_evaluate",
    "format_status",
    "handle_cli",
    "heater_safety_note",
    "pesticide_safety_note",
]
