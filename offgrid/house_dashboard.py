"""Web house dashboard readings, units and bounded history.

The Command Center web view shows real readings from the same device registry
that Studio and the phone page use.  This module turns the registry into
labelled values with real units, records a small private history under
``.offgrid/house-history.json``, and never merges temperature and propane into
one number.
"""

from __future__ import annotations

import math
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import house_state
from .devices import DeviceError, DeviceManager
from .private_state import parse_iso_stamp, read_private_json, utc_stamp, write_private_json

HISTORY_VERSION = 1
HISTORY_FILENAME = "house-history.json"
HISTORY_MAX_SAMPLES = 2500
HISTORY_MAX_AGE_SECONDS = 7.5 * 24 * 60 * 60
AUTO_SAMPLE_MIN_INTERVAL = 300
SAMPLE_KEYS = (
    "solar_w",
    "load_w",
    "battery_v",
    "battery_soc",
    "water_level",
    "water_level_unit",
    "water_use",
    "water_use_unit",
    "indoor_temp_c",
    "outdoor_temp_c",
    "temp_unit",
    "propane",
    "propane_unit",
    "humidity",
)

_READING_SPECS: Tuple[Tuple[str, str], ...] = (
    ("solar_w", "Solar power"),
    ("load_w", "House load"),
    ("battery_v", "Battery volts"),
    ("battery_soc", "Battery charge"),
    ("water_level", "Water tank level"),
    ("water_use", "Water use"),
    ("indoor_temp", "Indoor temperature"),
    ("outdoor_temp", "Outdoor temperature"),
    ("propane", "Propane"),
    ("humidity", "Indoor humidity"),
)

_UNIT_ALIASES = {
    "%": "%",
    "percent": "%",
    "pct": "%",
    "gal": "gal",
    "gallon": "gal",
    "gallons": "gal",
    "l": "L",
    "liter": "L",
    "liters": "L",
    "litre": "L",
    "litres": "L",
    "°f": "°F",
    "f": "°F",
    "degf": "°F",
    "deg f": "°F",
    "fahrenheit": "°F",
    "°c": "°C",
    "c": "°C",
    "degc": "°C",
    "deg c": "°C",
    "celsius": "°C",
    "w": "W",
    "kw": "kW",
    "wh": "Wh",
    "kwh": "kWh",
    "v": "V",
    "vdc": "V",
    "volt": "V",
    "volts": "V",
    "lb": "lb",
    "lbs": "lb",
    "pound": "lb",
    "pounds": "lb",
}
_TEMPERATURE_UNITS = ("°F", "°C")
_POWER_UNITS = ("W", "kW")
_VOLTAGE_UNITS = ("V",)
_VOLUME_UNITS = ("gal", "L")
_LITERS_TO_GALLONS = 0.2641720524


class HouseDashboardError(ValueError):
    """A house dashboard value or history file that cannot be stored."""


def history_path(root: Path) -> Path:
    return Path(root) / ".offgrid" / HISTORY_FILENAME


def _norm_unit(value: Any) -> str:
    text = str(value or "").strip().lower().replace("º", "°")
    text = " ".join(text.split())
    return _UNIT_ALIASES.get(text, text)


def _point_number(point: Dict[str, Any]) -> Optional[float]:
    raw = point.get("value")
    if isinstance(raw, bool) or raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _rounded(value: float) -> Any:
    rounded = round(value, 1)
    if abs(rounded - round(rounded)) < 1e-9:
        return int(round(rounded))
    return rounded


def _format_reading(value: Any, unit: str) -> str:
    if isinstance(value, bool):
        return "On" if value else "Off"
    if isinstance(value, int):
        number = str(value)
    else:
        number = f"{float(value):.1f}".rstrip("0").rstrip(".")
        if number in ("-0", ""):
            number = "0"
    if not unit:
        return number
    if unit == "%":
        return number + "%"
    return f"{number} {unit}"


def _point_haystack(device_name: str, point: Dict[str, Any]) -> str:
    parts = [
        str(device_name or ""),
        str(point.get("name") or ""),
        str(point.get("description") or ""),
        str(point.get("kind") or ""),
    ]
    text = " ".join(parts).lower()
    text = re.sub(r"[_\-/]+", " ", text)
    return " ".join(text.split())


def _clean_text(value: Any, limit: int = 160) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
    return text[:limit]


def empty_reading(label: str) -> Dict[str, Any]:
    return {
        "available": False,
        "value": None,
        "unit": "",
        "display": "—",
        "label": label,
        "device": "",
        "point": "",
        "note": "No reading",
    }


def empty_readings() -> Dict[str, Dict[str, Any]]:
    return {key: empty_reading(label) for key, label in _READING_SPECS}


def _reading(
    key: str,
    value: Any,
    unit: str,
    device: str,
    point: str,
    note: str = "",
) -> Dict[str, Any]:
    label = dict(_READING_SPECS)[key]
    return {
        "available": True,
        "value": value,
        "unit": unit,
        "display": _format_reading(value, unit),
        "label": label,
        "device": _clean_text(device, 80),
        "point": _clean_text(point, 80),
        "note": _clean_text(note, 120),
    }


def _temperature_c(value: float, unit: str) -> float:
    if unit == "°F":
        return (value - 32.0) * 5.0 / 9.0
    return value


def build_readings(devices: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Derive labelled real-unit readings from device snapshot points.

    Temperature and propane always stay in separate reading entries.  No
    combined warmth percentage is produced anywhere in this module.
    """

    candidates: Dict[str, List[Tuple[int, Dict[str, Any]]]] = {
        key: [] for key, _label in _READING_SPECS
    }

    def add(
        key: str,
        score: int,
        value: Any,
        unit: str,
        device: str,
        point: str,
        note: str = "",
    ) -> None:
        candidates[key].append((score, _reading(key, value, unit, device, point, note)))

    for device in devices if isinstance(devices, list) else []:
        if not isinstance(device, dict):
            continue
        device_name = str(device.get("name") or "")
        points = device.get("points")
        for point in points if isinstance(points, list) else []:
            if not isinstance(point, dict):
                continue
            point_name = str(point.get("name") or "")
            unit = _norm_unit(point.get("unit"))
            text = _point_haystack(device_name, point)
            number = _point_number(point)

            if number is not None and unit == "%":
                if re.search(r"\bbatt(?:ery|eries)?\b", text):
                    add("battery_soc", 4, _rounded(number), "%", device_name, point_name)
                elif re.search(r"\bpropane\b|\blpg\b", text):
                    add("propane", 4, _rounded(number), "%", device_name, point_name)
                elif re.search(r"\bhumid(?:ity)?\b", text):
                    add("humidity", 3, _rounded(number), "%", device_name, point_name)

            if number is not None and unit in _VOLUME_UNITS:
                gallons = _rounded(
                    number if unit == "gal" else number * _LITERS_TO_GALLONS
                )
                if re.search(r"\bpropane\b|\blpg\b", text):
                    add("propane", 4, gallons, "gal", device_name, point_name)
                    continue
                if re.search(r"\b(fuel|gas)\b", text):
                    continue
                if re.search(r"\bwater\b", text) or re.search(
                    r"\b(cistern|fresh|tank)\b", text
                ):
                    is_use = bool(
                        re.search(r"\b(use|usage|used|consumption|flow|draw)\b", text)
                    )
                    if is_use:
                        add("water_use", 4, gallons, "gal", device_name, point_name)
                    else:
                        score = 4 if re.search(r"\bwater\b", text) else 2
                        add("water_level", score, gallons, "gal", device_name, point_name)
                continue

            if number is not None and unit == "lb":
                if re.search(r"\bpropane\b|\blpg\b", text):
                    add("propane", 4, _rounded(number), "lb", device_name, point_name)
                continue

            if number is not None and unit in _VOLTAGE_UNITS:
                if re.search(r"\bbatt(?:ery|eries)?\b", text):
                    add("battery_v", 4, _rounded(number), "V", device_name, point_name)
                continue

            if number is not None and unit in _TEMPERATURE_UNITS:
                has_temp_word = bool(re.search(r"\btemp(?:erature)?\b", text)) or str(
                    point.get("kind") or ""
                ).lower() in ("temperature", "temp")
                excluded = bool(
                    re.search(
                        r"\b(propane|lpg|water|soil|compost|freezer|fridge|"
                        r"refrigerator|garage|attic|shed|barn|greenhouse|coop)\b",
                        text,
                    )
                )
                if has_temp_word and not excluded:
                    if re.search(
                        r"\b(outdoor|outside|exterior|weather|forecast)\b", text
                    ):
                        add(
                            "outdoor_temp",
                            4,
                            _rounded(number),
                            unit,
                            device_name,
                            point_name,
                        )
                    elif re.search(
                        r"\b(indoor|inside|interior|room|living|bedroom|"
                        r"kitchen|hall|hallway|office|thermostat|cabin|"
                        r"house|home)\b",
                        text,
                    ):
                        add(
                            "indoor_temp",
                            4,
                            _rounded(number),
                            unit,
                            device_name,
                            point_name,
                        )
                continue

            if number is not None and unit in _POWER_UNITS:
                watts = _rounded(number * 1000 if unit == "kW" else number)
                if re.search(r"\b(solar|pv|photovoltaic)\b", text):
                    add("solar_w", 4, watts, "W", device_name, point_name)
                elif re.search(r"\bgenerator\b|\bgenset\b", text):
                    add("load_w", 1, watts, "W", device_name, point_name, "Generator output")
                elif not re.search(
                    r"\bbatt(?:ery|eries)?\b", text
                ):
                    if re.search(r"\b(load|house|home)\b", text):
                        score = 4
                    elif re.search(r"\b(power|usage|consumption|watts?)\b", text):
                        score = 2
                    else:
                        score = 0
                    if score:
                        add("load_w", score, watts, "W", device_name, point_name)

    readings: Dict[str, Dict[str, Any]] = {}
    for key, label in _READING_SPECS:
        pool = candidates.get(key) or []
        if pool:
            pool.sort(key=lambda pair: -pair[0])
            readings[key] = pool[0][1]
        else:
            readings[key] = empty_reading(label)
    return readings


def sample_from_readings(readings: Dict[str, Any], stamp: str) -> Dict[str, Any]:
    """Build one bounded numeric history sample from the current readings."""

    sample: Dict[str, Any] = {"at": stamp}

    def numeric(key: str) -> Optional[float]:
        item = readings.get(key) if isinstance(readings, dict) else None
        if not isinstance(item, dict) or not item.get("available"):
            return None
        value = item.get("value")
        if isinstance(value, bool) or value is None:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        if number != number or number in (float("inf"), float("-inf")):
            return None
        return number

    solar = numeric("solar_w")
    if solar is not None:
        sample["solar_w"] = round(solar, 1)
    load = numeric("load_w")
    if load is not None:
        sample["load_w"] = round(load, 1)
    volts = numeric("battery_v")
    if volts is not None:
        sample["battery_v"] = round(volts, 2)
    soc = numeric("battery_soc")
    if soc is not None:
        sample["battery_soc"] = round(soc, 1)
    level = numeric("water_level")
    if level is not None:
        sample["water_level"] = round(level, 1)
        sample["water_level_unit"] = str(readings["water_level"].get("unit") or "%")
    use = numeric("water_use")
    if use is not None:
        sample["water_use"] = round(use, 1)
        sample["water_use_unit"] = str(readings["water_use"].get("unit") or "gal")
    indoor = readings.get("indoor_temp") if isinstance(readings, dict) else None
    outdoor = readings.get("outdoor_temp") if isinstance(readings, dict) else None
    temp_unit = ""
    if isinstance(indoor, dict) and indoor.get("available"):
        value = numeric("indoor_temp")
        unit = str(indoor.get("unit") or "")
        if value is not None and unit in _TEMPERATURE_UNITS:
            sample["indoor_temp_c"] = round(_temperature_c(value, unit), 2)
            temp_unit = unit
    if isinstance(outdoor, dict) and outdoor.get("available"):
        value = numeric("outdoor_temp")
        unit = str(outdoor.get("unit") or "")
        if value is not None and unit in _TEMPERATURE_UNITS:
            sample["outdoor_temp_c"] = round(_temperature_c(value, unit), 2)
            if not temp_unit:
                temp_unit = unit
    if temp_unit:
        sample["temp_unit"] = temp_unit
    propane = numeric("propane")
    if propane is not None:
        sample["propane"] = round(propane, 1)
        sample["propane_unit"] = str(readings["propane"].get("unit") or "%")
    humidity = numeric("humidity")
    if humidity is not None:
        sample["humidity"] = round(humidity, 1)
    return sample


def _valid_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _clean_sample(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    at = raw.get("at")
    if not isinstance(at, str) or parse_iso_stamp(at) is None or len(at) > 40:
        return None
    cleaned: Dict[str, Any] = {"at": at}
    for key in SAMPLE_KEYS:
        value = raw.get(key)
        if key in ("water_level_unit", "water_use_unit", "temp_unit", "propane_unit"):
            if isinstance(value, str) and value in (
                "%",
                "gal",
                "L",
                "lb",
                "°F",
                "°C",
            ):
                cleaned[key] = value
        elif _valid_number(value):
            cleaned[key] = float(value) if key not in ("battery_v",) else round(float(value), 2)
    return cleaned if len(cleaned) > 1 else None


def read_history(root: Path) -> List[Dict[str, Any]]:
    """Read saved dashboard samples, ignoring missing or corrupt files."""

    raw = read_private_json(root, history_path(root))
    if not isinstance(raw, dict) or raw.get("version") != HISTORY_VERSION:
        return []
    samples = raw.get("samples")
    if not isinstance(samples, list):
        return []
    cleaned: List[Dict[str, Any]] = []
    for item in samples[-HISTORY_MAX_SAMPLES:]:
        sample = _clean_sample(item)
        if sample is not None:
            cleaned.append(sample)
    cleaned.sort(key=lambda item: parse_iso_stamp(item["at"]) or 0.0)
    return cleaned


def _prune_samples(
    samples: List[Dict[str, Any]], now_seconds: float
) -> List[Dict[str, Any]]:
    kept = []
    for sample in samples:
        stamp = parse_iso_stamp(sample.get("at"))
        if stamp is None:
            continue
        if now_seconds - stamp > HISTORY_MAX_AGE_SECONDS:
            continue
        if stamp > now_seconds + 300:
            continue
        kept.append(sample)
    kept.sort(key=lambda item: parse_iso_stamp(item["at"]) or 0.0)
    if len(kept) > HISTORY_MAX_SAMPLES:
        kept = kept[-HISTORY_MAX_SAMPLES:]
    return kept


def append_sample(
    root: Path,
    sample: Dict[str, Any],
    *,
    clock: Optional[Callable[[], float]] = None,
) -> List[Dict[str, Any]]:
    """Append a validated sample to the bounded private history."""

    clean = _clean_sample(sample)
    if clean is None or len(clean) <= 1:
        return read_history(root)
    try:
        now_seconds = float(clock()) if callable(clock) else time.time()
        if not math.isfinite(now_seconds):
            now_seconds = time.time()
    except Exception:  # noqa: BLE001 - keep history usable if a clock fails
        now_seconds = time.time()
    samples = _prune_samples(read_history(root) + [clean], now_seconds)
    write_private_json(
        root,
        history_path(root),
        {"version": HISTORY_VERSION, "samples": samples},
        error_cls=HouseDashboardError,
        invalid_message="The house history location is not safe.",
        failure_prefix="The house history could not be saved",
    )
    return samples


def snapshot_devices(manager: DeviceManager, readings: List[Any]) -> List[Dict[str, Any]]:
    """Turn manager devices and readings into the snapshot shape used above."""

    by_point = {(item.device, item.point): item for item in readings}
    devices: List[Dict[str, Any]] = []
    for device in manager.devices.values():
        points: List[Dict[str, Any]] = []
        for point in device.points.values():
            reading = by_point.get((device.name, point.name))
            ok = bool(reading and reading.ok)
            value = reading.value if ok else ""
            points.append(
                {
                    "name": _clean_text(point.name, 80),
                    "kind": _clean_text(point.kind, 40),
                    "unit": _clean_text(point.unit or (reading.unit if reading else ""), 20),
                    "description": _clean_text(point.description, 160),
                    "ok": ok,
                    "value": value if not isinstance(value, bool) else ("on" if value else "off"),
                    "state": value if isinstance(value, bool) else None,
                }
            )
        devices.append(
            {
                "name": _clean_text(device.name, 80),
                "adapter": _clean_text(device.adapter, 40),
                "points": points,
            }
        )
    return devices


def _now_seconds(clock: Optional[Callable[[], float]] = None) -> float:
    try:
        value = float(clock()) if callable(clock) else time.time()
    except Exception:  # noqa: BLE001 - keep sampling usable if a clock fails
        value = time.time()
    return value if math.isfinite(value) else time.time()


def sample_is_due(
    root: Path,
    min_interval: float = AUTO_SAMPLE_MIN_INTERVAL,
    *,
    clock: Optional[Callable[[], float]] = None,
) -> bool:
    """Return True when the newest history sample is old enough to add one."""

    history = read_history(root)
    if not history:
        return True
    last = parse_iso_stamp(history[-1].get("at"))
    if last is None:
        return True
    now_seconds = _now_seconds(clock)
    try:
        interval = float(min_interval)
    except (TypeError, ValueError):
        interval = AUTO_SAMPLE_MIN_INTERVAL
    if interval <= 0:
        return True
    return now_seconds - last >= interval or last > now_seconds + 300


def record_if_due(
    root: Path,
    config: Any = None,
    *,
    min_interval: float = AUTO_SAMPLE_MIN_INTERVAL,
    clock: Optional[Callable[[], float]] = None,
) -> bool:
    """Record one real sample when due; cheap when nothing should change."""

    if not sample_is_due(root, min_interval, clock=clock):
        return False
    payload = collect_dashboard(root, config, clock=clock, min_interval=min_interval)
    return bool(payload.get("recorded"))


def collect_dashboard(
    root: Path,
    config: Any = None,
    *,
    clock: Optional[Callable[[], float]] = None,
    min_interval: float = 0.0,
) -> Dict[str, Any]:
    """Return readings, history and shared arm state for the web dashboard."""

    house = house_state.read_state(root)
    history = read_history(root)
    payload: Dict[str, Any] = {
        "house": house,
        "connected": False,
        "readings": empty_readings(),
        "history": history,
        "message": "Connect Home Assistant in Studio on your computer.",
        "warnings": [],
        "recorded": False,
        "updated_at": utc_stamp(clock),
    }
    try:
        manager = DeviceManager(root, config)
    except Exception as exc:  # noqa: BLE001 - dashboard stays usable
        payload["message"] = "The home device registry could not be read."
        payload["warnings"] = [_clean_text(exc, 200)]
        return payload
    if not manager.devices:
        return payload
    try:
        raw_readings = manager.read()
    except DeviceError as exc:
        payload["message"] = "Home readings could not be read: " + _clean_text(exc, 160)
        return payload
    except Exception as exc:  # noqa: BLE001 - keep the dashboard usable
        payload["message"] = "Home readings could not be read: " + _clean_text(exc, 160)
        return payload
    devices = snapshot_devices(manager, raw_readings)
    readings = build_readings(devices)
    payload["readings"] = readings
    payload["warnings"] = [_clean_text(item, 200) for item in manager.warnings[:12]]
    if not any(item.get("available") for item in readings.values()):
        payload["connected"] = False
        payload["message"] = (
            "Home devices are configured, but no readings are available "
            "right now. Check Home Assistant or the device registry."
        )
        return payload
    payload["connected"] = True
    payload["message"] = (
        "Real readings from Home Assistant on this computer. "
        "Temperature and propane stay separate."
    )
    stamp = utc_stamp(clock)
    sample = sample_from_readings(readings, stamp)
    due = min_interval <= 0 or sample_is_due(root, min_interval, clock=clock)
    if len(sample) > 1 and due:
        try:
            history = append_sample(root, sample, clock=clock)
            payload["recorded"] = True
        except HouseDashboardError as exc:
            payload["history_warning"] = _clean_text(exc, 200)
    payload["history"] = history
    return payload


__all__ = [
    "HISTORY_FILENAME",
    "HISTORY_VERSION",
    "AUTO_SAMPLE_MIN_INTERVAL",
    "HouseDashboardError",
    "append_sample",
    "build_readings",
    "collect_dashboard",
    "empty_readings",
    "history_path",
    "read_history",
    "record_if_due",
    "sample_from_readings",
    "sample_is_due",
    "snapshot_devices",
]
