"""Local greenhouse and equipment sensor checks -- advice only, never control.

This module reads local sensor data, compares it with explicit limits and
reports advice. It is offline and read-only: it imports no network, shell or
hardware code, it never switches a pump, fan, heater or valve, and it has no
remote command path. The operator decides what to do.

JSON input schema
-----------------
A readings file (or dict) is one JSON object keyed by sensor name::

    {
      "temperature_c": 22.5,
      "humidity_pct": {"value": 55.0, "at": 1733000000},
      "soil_moisture_pct": {"value": 38.0, "at": 1733000120},
      "water_level_pct": 70.0
    }

* ``temperature_c``: degrees Celsius, physical range -100..100.
* ``humidity_pct``: relative humidity percent, range 0..100.
* ``soil_moisture_pct``: soil moisture percent, range 0..100.
* ``water_level_pct``: optional reservoir level percent, range 0..100.

A reading is either a scalar number (treated as current for this check) or an
object with ``value`` and optional ``at`` (Unix seconds). Objects whose ``at``
is older than ``max_age_seconds`` are stale; ``at`` more than 300 seconds in
the future is invalid. Booleans, NaN, infinity, strings and out-of-range
readings are marked invalid. Unknown sensor names are ignored.

Limits JSON object (all fields optional; defaults are conservative starting
advice, not crop-specific)::

    {
      "temperature_min_c": 5.0,
      "temperature_max_c": 35.0,
      "humidity_min_pct": 30.0,
      "humidity_max_pct": 80.0,
      "soil_moisture_min_pct": 25.0,
      "water_min_pct": null
    }

Temperature limits must stay within -40..70 C, percent limits within 0..100,
and minimums must be lower than maximums. ``water_min_pct`` is optional; when
it is set, a missing, stale or invalid water reading is critical. Missing,
stale or invalid temperature, humidity or soil readings are always critical.

Report schema
-------------
``evaluate_greenhouse`` returns a plain dict::

    {
      "version": 1,
      "created": 1733000000.0,
      "status": "ok" | "needs_attention" | "fail_safe",
      "fail_safe": false,
      "local_only": true,
      "actuation_allowed": false,
      "automatic_control": false,
      "actions": ["ventilate", "heat", "humidify", "water",
                  "refill_reservoir", "inspect_sensor", "hold"],
      "instructions": ["...", "..."],
      "max_age_seconds": 900.0,
      "limits": { ... same keys as limits input ... },
      "sensors": {
        "temperature_c": {
          "status": "ok" | "low" | "high" | "stale" | "missing" | "invalid",
          "value": 22.5 | null,
          "at": 1733000000.0 | null,
          "age_seconds": 0.0 | null,
          "critical": true,
          "advice": "..."
        },
        "...": { ... same fields for humidity_pct, soil_moisture_pct,
                 water_level_pct ... }
      }
    }

``status`` is ``fail_safe`` when any critical reading is missing, stale or
invalid, ``needs_attention`` when there is advice or a non-critical sensor to
inspect, and ``ok`` otherwise. Fail-safe reports include an explicit hold
instruction: "do not actuate from stale/missing data; check locally".
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MODULE_VERSION = 1
DEFAULT_MAX_AGE_SECONDS = 900.0
MAX_AGE_SECONDS_LIMIT = 7.0 * 24.0 * 3600.0
MAX_FUTURE_SKEW_SECONDS = 300.0
MAX_READINGS_BYTES = 256 * 1024

FAIL_SAFE_INSTRUCTION = "do not actuate from stale/missing data; check locally"
LOCAL_NOTE = (
    "Advice only: you decide what to do; check plants, equipment and local "
    "conditions first. This build does not control hardware and has no remote "
    "control path."
)
STARTING_NOTE = (
    "Default limits are conservative starting advice, not crop-specific; set "
    "explicit limits for your crop and equipment."
)

SENSOR_NAMES: Tuple[str, ...] = (
    "temperature_c",
    "humidity_pct",
    "soil_moisture_pct",
    "water_level_pct",
)
SENSOR_UNITS = {
    "temperature_c": " C",
    "humidity_pct": "%",
    "soil_moisture_pct": "%",
    "water_level_pct": "%",
}
READING_BOUNDS: Dict[str, Tuple[float, float]] = {
    "temperature_c": (-100.0, 100.0),
    "humidity_pct": (0.0, 100.0),
    "soil_moisture_pct": (0.0, 100.0),
    "water_level_pct": (0.0, 100.0),
}
LIMIT_FIELDS: Tuple[str, ...] = (
    "temperature_min_c",
    "temperature_max_c",
    "humidity_min_pct",
    "humidity_max_pct",
    "soil_moisture_min_pct",
    "water_min_pct",
)


class GreenhouseError(ValueError):
    """A clean, user-facing error for bad greenhouse input."""


def _safe_text(value: Any, limit: int = 200) -> str:
    """Turn a value into one UTF-8-safe printable line."""
    raw = str(value if value is not None else "")
    raw = raw.encode("utf-8", "replace").decode("utf-8")
    raw = "".join(ch if ch.isprintable() else " " for ch in raw)
    return " ".join(raw.split())[:limit]


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GreenhouseError(f"{label} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise GreenhouseError(f"{label} must be a finite number")
    return number


def _bounded_number(value: Any, label: str, low: float, high: float) -> float:
    number = _number(value, label)
    if number < low or number > high:
        raise GreenhouseError(
            f"{label} must be between {low:g} and {high:g}"
        )
    return number


@dataclass(frozen=True)
class GreenhouseLimits:
    """Explicit local limits. Defaults are conservative starting advice only."""

    temperature_min_c: float = 5.0
    temperature_max_c: float = 35.0
    humidity_min_pct: float = 30.0
    humidity_max_pct: float = 80.0
    soil_moisture_min_pct: float = 25.0
    water_min_pct: Optional[float] = None

    def __post_init__(self) -> None:
        temp_min = _bounded_number(
            self.temperature_min_c, "temperature_min_c", -40.0, 70.0
        )
        temp_max = _bounded_number(
            self.temperature_max_c, "temperature_max_c", -40.0, 70.0
        )
        if temp_min >= temp_max:
            raise GreenhouseError(
                "temperature_min_c must be lower than temperature_max_c"
            )
        humidity_min = _bounded_number(
            self.humidity_min_pct, "humidity_min_pct", 0.0, 100.0
        )
        humidity_max = _bounded_number(
            self.humidity_max_pct, "humidity_max_pct", 0.0, 100.0
        )
        if humidity_min >= humidity_max:
            raise GreenhouseError(
                "humidity_min_pct must be lower than humidity_max_pct"
            )
        _bounded_number(
            self.soil_moisture_min_pct, "soil_moisture_min_pct", 0.0, 100.0
        )
        if self.water_min_pct is not None:
            _bounded_number(self.water_min_pct, "water_min_pct", 0.0, 100.0)

    @classmethod
    def from_dict(cls, data: Any) -> "GreenhouseLimits":
        if data is None:
            return cls()
        if isinstance(data, cls):
            return data
        if not isinstance(data, Mapping):
            raise GreenhouseError("limits must be a JSON object")
        unknown: List[str] = []
        for key in data:
            if key not in LIMIT_FIELDS:
                unknown.append(_safe_text(key, 40))
        if unknown:
            raise GreenhouseError(
                "unknown limit field(s): " + ", ".join(sorted(set(unknown))[:5])
            )
        values = {key: data[key] for key in LIMIT_FIELDS if key in data}
        return cls(**values)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "temperature_min_c": float(self.temperature_min_c),
            "temperature_max_c": float(self.temperature_max_c),
            "humidity_min_pct": float(self.humidity_min_pct),
            "humidity_max_pct": float(self.humidity_max_pct),
            "soil_moisture_min_pct": float(self.soil_moisture_min_pct),
            "water_min_pct": (
                None if self.water_min_pct is None else float(self.water_min_pct)
            ),
        }


DEFAULT_LIMITS = GreenhouseLimits()


def _parse_limits(limits: Any) -> GreenhouseLimits:
    if limits is None:
        return DEFAULT_LIMITS
    if isinstance(limits, GreenhouseLimits):
        return limits
    if isinstance(limits, Mapping):
        return GreenhouseLimits.from_dict(limits)
    raise GreenhouseError("limits must be a GreenhouseLimits object or JSON object")


def load_readings(path: Any) -> Dict[str, Any]:
    """Read one local readings JSON object; raise GreenhouseError on bad input."""
    try:
        target = Path(path)
    except (TypeError, ValueError, OSError):
        raise GreenhouseError("readings path is required") from None
    try:
        size = target.stat().st_size
    except OSError as exc:
        raise GreenhouseError(f"cannot read readings file: {exc}") from None
    if size > MAX_READINGS_BYTES:
        raise GreenhouseError(
            f"readings file is too large (limit {MAX_READINGS_BYTES} bytes)"
        )
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise GreenhouseError(f"cannot read readings file: {exc}") from None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise GreenhouseError(
            "readings file is not valid UTF-8 JSON"
        ) from None
    if not isinstance(data, dict):
        raise GreenhouseError("readings file must contain one JSON object")
    return data


def _parse_reading(
    name: str,
    readings: Mapping,
    now: float,
    max_age_seconds: float,
) -> Dict[str, Any]:
    """Validate one reading's shape, timestamp and physical range."""
    parsed: Dict[str, Any] = {
        "status": "ok",
        "value": None,
        "at": None,
        "age_seconds": None,
        "detail": "",
    }
    if name not in readings:
        parsed.update(status="missing", detail="reading is missing")
        return parsed
    raw = readings.get(name)
    value_raw = raw
    at: Optional[float] = None
    if isinstance(raw, Mapping):
        if "value" not in raw:
            parsed.update(
                status="invalid", detail="reading object has no value"
            )
            return parsed
        value_raw = raw.get("value")
        at_raw = raw.get("at")
        if at_raw is not None:
            if (
                isinstance(at_raw, bool)
                or not isinstance(at_raw, (int, float))
                or not math.isfinite(float(at_raw))
                or float(at_raw) <= 0
            ):
                parsed.update(
                    status="invalid",
                    detail="reading timestamp is not a valid Unix time",
                )
                return parsed
            at = float(at_raw)
            if at > now + MAX_FUTURE_SKEW_SECONDS:
                parsed.update(
                    status="invalid",
                    detail="reading timestamp is in the future; check the sensor clock",
                )
                return parsed
    if isinstance(value_raw, bool) or not isinstance(value_raw, (int, float)):
        parsed.update(status="invalid", detail="reading value is not a number")
        return parsed
    value = float(value_raw)
    if not math.isfinite(value):
        parsed.update(status="invalid", detail="reading value is not finite")
        return parsed
    low, high = READING_BOUNDS[name]
    if value < low or value > high:
        parsed.update(
            status="invalid", detail="reading value is outside the physical range"
        )
        return parsed
    age: Optional[float] = None
    if at is not None:
        age = max(0.0, now - at)
        if age > max_age_seconds:
            parsed.update(
                status="stale",
                value=value,
                at=at,
                age_seconds=age,
                detail="reading is older than the freshness limit",
            )
            return parsed
    parsed.update(value=value, at=at, age_seconds=age)
    return parsed


def evaluate_greenhouse(
    readings: Any,
    limits: Any = None,
    now: Optional[float] = None,
    max_age_seconds: Optional[float] = None,
) -> Dict[str, Any]:
    """Evaluate local readings against explicit limits; return advice only.

    This function never controls equipment. Bad readings become fail-safe
    advice instead of raising; bad configuration raises GreenhouseError.
    """
    if now is None:
        now_value = float(time.time())
    else:
        now_value = _number(now, "now")
        if now_value <= 0:
            raise GreenhouseError("now must be a positive Unix time")
    limits_obj = _parse_limits(limits)
    if max_age_seconds is None:
        max_age = DEFAULT_MAX_AGE_SECONDS
    else:
        max_age = _number(max_age_seconds, "max_age_seconds")
        if max_age <= 0 or max_age > MAX_AGE_SECONDS_LIMIT:
            raise GreenhouseError(
                f"max_age_seconds must be between 0 and {MAX_AGE_SECONDS_LIMIT:g}"
            )
    if not isinstance(readings, Mapping):
        raise GreenhouseError("readings must be a JSON object")

    actions: List[str] = []

    def add_action(action: str) -> None:
        if action not in actions:
            actions.append(action)

    sensors: Dict[str, Dict[str, Any]] = {}
    fail_safe = False

    for name in SENSOR_NAMES:
        parsed = _parse_reading(name, readings, now_value, max_age)
        status = str(parsed["status"])
        value = parsed["value"]
        critical = True
        if name == "water_level_pct":
            critical = limits_obj.water_min_pct is not None
        advice = ""

        if status in ("missing", "stale", "invalid"):
            if name == "water_level_pct" and not critical:
                if status == "missing":
                    advice = "optional water sensor is not configured"
                else:
                    advice = (
                        f"{parsed['detail']}; inspect the local sensor before "
                        "using a water reading"
                    )
                    add_action("inspect_sensor")
            else:
                fail_safe = True
                if status == "missing":
                    advice = (
                        "critical reading is missing; inspect the local sensor; "
                        + FAIL_SAFE_INSTRUCTION
                    )
                elif status == "stale":
                    advice = "critical reading is stale; " + FAIL_SAFE_INSTRUCTION
                else:
                    advice = (
                        f"critical reading is invalid ({parsed['detail']}); "
                        + FAIL_SAFE_INSTRUCTION
                    )
                add_action("inspect_sensor")
                add_action("hold")
        elif name == "temperature_c":
            assert value is not None
            low = float(limits_obj.temperature_min_c)
            high = float(limits_obj.temperature_max_c)
            if value < low:
                status = "low"
                advice = (
                    f"temperature is below the configured minimum {low:g} C; "
                    "check locally before any heating"
                )
                add_action("heat")
            elif value > high:
                status = "high"
                advice = (
                    f"temperature is above the configured maximum {high:g} C; "
                    "ventilate or shade if safe, then check locally"
                )
                add_action("ventilate")
            else:
                advice = "within the configured temperature limits"
        elif name == "humidity_pct":
            assert value is not None
            low = float(limits_obj.humidity_min_pct)
            high = float(limits_obj.humidity_max_pct)
            if value < low:
                status = "low"
                advice = (
                    f"humidity is below the configured minimum {low:g}%; "
                    "humidify only if safe for the crop and equipment"
                )
                add_action("humidify")
            elif value > high:
                status = "high"
                advice = (
                    f"humidity is above the configured maximum {high:g}%; "
                    "ventilate if safe to reduce moisture"
                )
                add_action("ventilate")
            else:
                advice = "within the configured humidity limits"
        elif name == "soil_moisture_pct":
            assert value is not None
            low = float(limits_obj.soil_moisture_min_pct)
            if value < low:
                status = "low"
                advice = (
                    f"soil moisture is below the configured minimum {low:g}%; "
                    "water locally if plants need it"
                )
                add_action("water")
            else:
                advice = "at or above the configured soil moisture minimum"
        elif name == "water_level_pct":
            assert value is not None
            if limits_obj.water_min_pct is None:
                advice = "no reservoir limit configured; reading shown only"
            else:
                low = float(limits_obj.water_min_pct)
                if value < low:
                    status = "low"
                    advice = (
                        f"reservoir level is below the configured minimum "
                        f"{low:g}%; refill the reservoir locally"
                    )
                    add_action("refill_reservoir")
                else:
                    advice = "at or above the configured reservoir minimum"

        sensors[name] = {
            "status": status,
            "value": value,
            "at": parsed["at"],
            "age_seconds": parsed["age_seconds"],
            "critical": critical,
            "advice": advice,
        }

    if fail_safe:
        overall = "fail_safe"
    elif actions:
        overall = "needs_attention"
    else:
        overall = "ok"

    instructions: List[str] = []
    if fail_safe:
        instructions.append("fail-safe: " + FAIL_SAFE_INSTRUCTION)
    instructions.extend([LOCAL_NOTE, STARTING_NOTE])

    return {
        "version": MODULE_VERSION,
        "created": now_value,
        "status": overall,
        "fail_safe": fail_safe,
        "local_only": True,
        "actuation_allowed": False,
        "automatic_control": False,
        "actions": actions,
        "instructions": instructions,
        "max_age_seconds": max_age,
        "limits": limits_obj.as_dict(),
        "sensors": sensors,
    }


def describe_report(report: Any) -> List[str]:
    """Plain-language lines for a greenhouse report; safe on partial input."""
    if not isinstance(report, Mapping):
        return ["Greenhouse sensor check: no valid report available"]
    status = _safe_text(report.get("status") or "unknown", 40)
    lines = [
        "Greenhouse sensor check (local only; advice only, no automatic control)",
        f"  status: {status}",
    ]
    created = report.get("created")
    if (
        isinstance(created, (int, float))
        and not isinstance(created, bool)
        and math.isfinite(float(created))
        and float(created) > 0
    ):
        lines.append(
            "  checked: "
            + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(created)))
        )
    if report.get("fail_safe"):
        lines.append("  FAIL-SAFE: " + FAIL_SAFE_INSTRUCTION)
    sensors = report.get("sensors")
    if isinstance(sensors, Mapping):
        lines.append("  sensors:")
        for name in SENSOR_NAMES:
            info = sensors.get(name)
            if not isinstance(info, Mapping):
                continue
            sensor_status = _safe_text(info.get("status") or "unknown", 20)
            value = info.get("value")
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(float(value))
            ):
                shown = f"{float(value):g}{SENSOR_UNITS.get(name, '')}"
            else:
                shown = "no value"
            advice = _safe_text(info.get("advice"), 240)
            line = f"    {name}: {shown} [{sensor_status}]"
            if advice:
                line += " " + advice
            lines.append(line)
    actions = report.get("actions")
    if isinstance(actions, (list, tuple)) and actions:
        lines.append(
            "  actions: " + ", ".join(_safe_text(item, 40) for item in actions)
        )
    else:
        lines.append("  actions: none")
    instructions = report.get("instructions")
    if isinstance(instructions, (list, tuple)):
        for item in instructions:
            lines.append("  - " + _safe_text(item, 300))
    return lines


__all__ = [
    "DEFAULT_LIMITS",
    "DEFAULT_MAX_AGE_SECONDS",
    "FAIL_SAFE_INSTRUCTION",
    "GreenhouseError",
    "GreenhouseLimits",
    "MAX_AGE_SECONDS_LIMIT",
    "MAX_READINGS_BYTES",
    "SENSOR_NAMES",
    "describe_report",
    "evaluate_greenhouse",
    "load_readings",
]
