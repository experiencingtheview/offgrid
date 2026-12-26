"""Weather station brain: local readings, local history and simple cues.

This tool keeps a short local history from a weather sensor or manual
readings, shows a small trend-based estimate and raises plain-language cues for
frost, wind at your own limit, rain and arroyo or wash flooding.

Honest limits, stated plainly:

* Readings come from manual entries or the built-in device simulator in
  ``.offgrid/devices.json``.  No real sensor hardware has been tested or is
  claimed.
* The "forecast" is a local trend estimate from your own readings.  It is not
  an official forecast.  Check the National Weather Service for watches and
  warnings.
* Frost warning (5 C, 41 F) and freeze danger (2 C, 36 F) are conservative
  OffGrid defaults that warn earlier than freezing.  They are not a
  manufacturer's limit.
* OffGrid sets no wind danger line.  Wind alerts only use the limit you set.
* OffGrid does not know whether water is rising in your wash.  An arroyo cue
  only tells you to check conditions and stay out of moving water.
* Nothing here uses the network.  All state stays under ``.offgrid/field/``.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "weather.json"
SCHEMA_VERSION = 1

MAX_HISTORY = 240
MAX_NOTES = 300
MAX_TEXT = 120

DEFAULT_FROST_WARNING_C = 5.0
DEFAULT_FROST_CRITICAL_C = 2.0

LEVEL_RANK = {"none": 0, "notice": 1, "warning": 2, "critical": 3}

SOURCE_IDS = (
    "nws-cold",
    "nws-cold-during",
    "nws-heat",
    "nws-wind",
    "nws-flood",
    "nws-arroyo",
)

LOCAL_TREND_NOTE = (
    "This is a local trend estimate from your own readings, not an official "
    "forecast. Check the National Weather Service for watches and warnings."
)

HARDWARE_NOTE = (
    "Readings come from manual entries or the built-in device simulator only. "
    "No real weather sensor hardware has been tested or is claimed."
)

_ARROYO_RE = re.compile(
    r"\b(?:arroyo|wash|dry\s+(?:creek|creek\s+bed|river\s+bed|gully|wash)|"
    r"flash\s+flood|low\s+crossing|dip\s+in\s+the\s+road)\b",
    re.IGNORECASE,
)

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")


class WeatherError(ValueError):
    """A weather setting, reading or action was not valid."""


def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _slug(value: Any, label: str) -> str:
    text = _clean(value, 80).lower()
    text = re.sub(r"[^a-z0-9_.-]+", "-", text).strip("-.")
    if not text or not _SLUG_RE.match(text) or ".." in text:
        raise WeatherError(
            f"{label} must be a short name using letters, digits, '.', '-' or '_'"
        )
    return text


def _number(
    value: Any,
    label: str,
    minimum: float,
    maximum: float,
    *,
    optional: bool = False,
) -> Optional[float]:
    if value is None or (isinstance(value, str) and not value.strip()):
        if optional:
            return None
        raise WeatherError(f"{label} is required")
    if isinstance(value, bool):
        raise WeatherError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise WeatherError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise WeatherError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def _path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "config": {
            "device": "",
            "temperature_point": "",
            "humidity_point": "",
            "wind_point": "",
            "rain_point": "",
            "pressure_point": "",
            "notes": "",
            "wind_warn_mph": None,
            "updated_at": "",
        },
        "history": [],
        "last_cues": [],
    }


def _load(root: Path) -> Dict[str, Any]:
    state = _empty_state()
    raw = read_private_json(Path(root).expanduser(), _path(root))
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    config = raw.get("config")
    if isinstance(config, Mapping):
        for key in state["config"]:
            if key in config:
                state["config"][key] = config[key]
    state["config"]["notes"] = _clean(state["config"].get("notes"), MAX_NOTES)
    history = raw.get("history")
    if isinstance(history, list):
        samples: List[Dict[str, Any]] = []
        for item in history[-MAX_HISTORY:]:
            if isinstance(item, Mapping):
                samples.append(dict(item))
        state["history"] = samples
    last_cues = raw.get("last_cues")
    if isinstance(last_cues, list):
        state["last_cues"] = [dict(item) for item in last_cues[:20] if isinstance(item, Mapping)]
    return state


def _save(root: Path, state: Mapping[str, Any]) -> None:
    base = Path(root).expanduser()
    target = _path(base)
    if not safe_state_path(base, target):
        raise WeatherError("the weather state path is not safe to write")
    write_private_json(
        base,
        target,
        {
            "version": SCHEMA_VERSION,
            "config": dict(state.get("config") or {}),
            "history": list(state.get("history") or [])[-MAX_HISTORY:],
            "last_cues": list(state.get("last_cues") or [])[:20],
        },
        error_cls=WeatherError,
        invalid_message="the weather state path is not safe to write",
        failure_prefix="the weather state could not be saved",
    )


def _log(root: Path, category: str, title: str, detail: str, **meta: Any) -> None:
    try:
        log_record(root, category, "weather", title, detail, meta=meta)
    except FieldLogError:
        pass


def configure(
    root: Any,
    *,
    device: str = "",
    temperature_point: str = "",
    humidity_point: str = "",
    wind_point: str = "",
    rain_point: str = "",
    pressure_point: str = "",
    notes: str = "",
    wind_warn_mph: Optional[float] = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Save the local weather station setup."""
    ws = Path(root).expanduser()
    device_name = _slug(device, "device") if device else ""
    points = {
        "temperature_point": _slug(temperature_point, "temperature point") if temperature_point else "",
        "humidity_point": _slug(humidity_point, "humidity point") if humidity_point else "",
        "wind_point": _slug(wind_point, "wind point") if wind_point else "",
        "rain_point": _slug(rain_point, "rain point") if rain_point else "",
        "pressure_point": _slug(pressure_point, "pressure point") if pressure_point else "",
    }
    if device_name and not any(points.values()):
        raise WeatherError("set at least one point when you choose a device")
    if any(points.values()) and not device_name:
        raise WeatherError("set --device when you choose a point")
    note_text = _clean(notes, MAX_NOTES)
    if not device_name and not note_text:
        raise WeatherError("set at least one device point or a note")
    wind_limit = _number(wind_warn_mph, "wind warning limit", 0.1, 300.0, optional=True)
    state = _load(ws)
    state["config"] = {
        "device": device_name,
        **points,
        "notes": note_text,
        "wind_warn_mph": wind_limit,
        "updated_at": utc_stamp(clock),
    }
    state["history"] = []
    state["last_cues"] = []
    _save(ws, state)
    return dict(state["config"])


def load_status(root: Any) -> Dict[str, Any]:
    """Return the plain status of the weather station."""
    ws = Path(root).expanduser()
    state = _load(ws)
    config = dict(state["config"])
    history = list(state["history"])
    configured = bool(
        config.get("device") or any(
            config.get(key)
            for key in (
                "temperature_point",
                "humidity_point",
                "wind_point",
                "rain_point",
                "pressure_point",
            )
        )
    )
    return {
        "configured": configured,
        "config": config,
        "samples": len(history),
        "latest": dict(history[-1]) if history else None,
        "history_file": str(_path(ws)),
        "hardware_note": HARDWARE_NOTE,
        "forecast_note": LOCAL_TREND_NOTE,
        "sources": sources(),
    }


def status(root: Any) -> Dict[str, Any]:
    return load_status(root)


def sources() -> List[Dict[str, str]]:
    """Return the verified sources used by the weather cues."""
    return source_records(SOURCE_IDS)


def record(
    root: Any,
    *,
    temp_c: Optional[float] = None,
    humidity_pct: Optional[float] = None,
    wind_mph: Optional[float] = None,
    rain_mm: Optional[float] = None,
    pressure_hpa: Optional[float] = None,
    clock: Optional[Callable[[], float]] = None,
    source: str = "manual",
) -> Dict[str, Any]:
    """Add one local reading to the bounded history."""
    ws = Path(root).expanduser()
    sample = {
        "at": utc_stamp(clock),
        "temp_c": _number(temp_c, "temperature", -70.0, 60.0, optional=True),
        "humidity_pct": _number(humidity_pct, "humidity", 0.0, 100.0, optional=True),
        "wind_mph": _number(wind_mph, "wind speed", 0.0, 300.0, optional=True),
        "rain_mm": _number(rain_mm, "rain", 0.0, 1000.0, optional=True),
        "pressure_hpa": _number(pressure_hpa, "pressure", 400.0, 1200.0, optional=True),
        "source": _clean(source, 40) or "manual",
    }
    if all(
        sample[key] is None
        for key in ("temp_c", "humidity_pct", "wind_mph", "rain_mm", "pressure_hpa")
    ):
        raise WeatherError(
            "give at least one reading: temperature, humidity, wind, rain or pressure"
        )
    state = _load(ws)
    state["history"].append(sample)
    state["history"] = state["history"][-MAX_HISTORY:]
    _save(ws, state)
    return sample


def _device_manager(root: Path) -> Any:
    from .devices import DeviceManager

    return DeviceManager(
        Path(root).expanduser(),
        SimpleNamespace(
            devices_file=".offgrid/devices.json",
            device_policy="",
            device_timeout=2,
            allow_dangerous_devices=False,
            devices_audit=".offgrid/devices-audit.jsonl",
        ),
    )


def _read_point(manager: Any, device: str, point: str) -> Optional[float]:
    if not point:
        return None
    try:
        readings = manager.read(device, point)
    except Exception:  # noqa: BLE001 - a missing or broken sensor is unknown
        return None
    if not readings:
        return None
    value = getattr(readings[0], "value", None)
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def sample(
    root: Any,
    manager: Any = None,
    clock: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Read configured points from the device registry and save one sample.

    Missing, broken or unanswered points are saved as ``None`` (unknown).  They
    are never treated as a normal reading.
    """
    ws = Path(root).expanduser()
    state = _load(ws)
    config = state["config"]
    device = str(config.get("device") or "")
    if not device:
        raise WeatherError(
            "no weather device is set up. Run: offgrid weather setup --device NAME --temperature-point POINT"
        )
    active = manager if manager is not None else _device_manager(ws)
    readings = {
        "temp_c": _read_point(active, device, str(config.get("temperature_point") or "")),
        "humidity_pct": _read_point(active, device, str(config.get("humidity_point") or "")),
        "wind_mph": _read_point(active, device, str(config.get("wind_point") or "")),
        "rain_mm": _read_point(active, device, str(config.get("rain_point") or "")),
        "pressure_hpa": _read_point(active, device, str(config.get("pressure_point") or "")),
    }
    unknown = [key for key, value in readings.items() if value is None]
    if len(unknown) == 5:
        raise WeatherError("no configured sensor answered. Check the device list and point names.")
    return record(ws, clock=clock, source="sensor", **readings)


def _trend(first: Optional[float], last: Optional[float]) -> str:
    if first is None or last is None:
        return "unknown"
    if last > first:
        return "rising"
    if last < first:
        return "falling"
    return "steady"


def forecast(root: Any, window: int = 12) -> Dict[str, Any]:
    """Make a small local trend estimate from your own recent readings."""
    ws = Path(root).expanduser()
    state = _load(ws)
    history = state["history"]
    try:
        size = int(window)
    except (TypeError, ValueError):
        raise WeatherError("window must be a whole number") from None
    if size < 2 or size > MAX_HISTORY:
        raise WeatherError(f"window must be between 2 and {MAX_HISTORY}")
    recent = history[-size:]
    samples = len(recent)
    result: Dict[str, Any] = {
        "kind": "local_trend_estimate",
        "samples": samples,
        "summary": "Not enough readings yet for a local trend. Add at least two readings.",
        "temperature_trend": "unknown",
        "temperature_change_c": None,
        "humidity_trend": "unknown",
        "pressure_trend": "unknown",
        "rain_recent_mm": None,
        "rain_expected": False,
        "confidence_note": LOCAL_TREND_NOTE,
        "window": size,
    }
    if samples < 2:
        return result

    temps = [row.get("temp_c") for row in recent if isinstance(row.get("temp_c"), (int, float))]
    humidity = [
        row.get("humidity_pct")
        for row in recent
        if isinstance(row.get("humidity_pct"), (int, float))
    ]
    pressure = [
        row.get("pressure_hpa")
        for row in recent
        if isinstance(row.get("pressure_hpa"), (int, float))
    ]
    rain_values = [
        row.get("rain_mm")
        for row in recent
        if isinstance(row.get("rain_mm"), (int, float))
    ]
    temp_trend = _trend(temps[0] if temps else None, temps[-1] if temps else None)
    humidity_trend = _trend(
        humidity[0] if humidity else None, humidity[-1] if humidity else None
    )
    pressure_trend = _trend(
        pressure[0] if pressure else None, pressure[-1] if pressure else None
    )
    rain_recent = round(sum(rain_values), 2) if rain_values else None
    temp_change = round(temps[-1] - temps[0], 1) if len(temps) >= 2 else None
    rain_expected = bool(rain_recent and rain_recent > 0)
    if pressure_trend == "falling" and humidity_trend == "rising":
        rain_expected = True

    bits: List[str] = []
    if temp_trend != "unknown":
        change = f" ({temp_change:+g} C)" if temp_change is not None else ""
        bits.append(f"Temperature is {temp_trend}{change} across the last {samples} readings.")
    if pressure_trend != "unknown":
        bits.append(f"Pressure is {pressure_trend}.")
    if humidity_trend != "unknown":
        bits.append(f"Humidity is {humidity_trend}.")
    if rain_recent is not None:
        bits.append(f"Rain recorded in this window: {rain_recent:g} mm.")
    if rain_expected:
        bits.append(
            "Rain is recorded or possible from the local trend. Plan for wet ground and "
            "check the National Weather Service for watches and warnings."
        )

    result.update(
        {
            "summary": " ".join(bits) if bits else result["summary"],
            "temperature_trend": temp_trend,
            "temperature_change_c": temp_change,
            "humidity_trend": humidity_trend,
            "pressure_trend": pressure_trend,
            "rain_recent_mm": rain_recent,
            "rain_expected": rain_expected,
        }
    )
    return result


def _cue(
    cue_id: str,
    level: str,
    title: str,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Tuple[str, ...],
) -> Dict[str, Any]:
    return {
        "id": cue_id,
        "level": level,
        "title": title,
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


def _arroyo_notes(notes: str) -> bool:
    return bool(_ARROYO_RE.search(notes or ""))


def cues(root: Any) -> List[Dict[str, Any]]:
    """Evaluate the latest reading and recent history for plain cues."""
    ws = Path(root).expanduser()
    state = _load(ws)
    config = state["config"]
    history = state["history"]
    out: List[Dict[str, Any]] = []
    if not history:
        return out
    latest = history[-1]
    temp = latest.get("temp_c")
    if isinstance(temp, (int, float)):
        if temp <= DEFAULT_FROST_CRITICAL_C:
            out.append(
                _cue(
                    "freeze-danger",
                    "critical",
                    "Freeze danger",
                    "Water and wet pipes can freeze at 0 C (32 F). At or below 2 C (36 F) "
                    "pipes, hoses and tender plants are in danger. OffGrid's frost warning "
                    "and freeze danger levels are conservative defaults, earlier than "
                    "freezing on purpose; they are not a manufacturer limit.",
                    "Frost on a windshield, a hard crust on puddles or grass, ice in a "
                    "hose or trough, and a thermometer at or below 2 C.",
                    "Protect exposed pipes, hoses, animals and plants now. Move portable "
                    "plants inside, disconnect hoses, drip a faucet, and keep indoor "
                    "temperatures at or above 55 F (about 13 C) if you heat.",
                    "If water is already leaking or a pipe has burst, close the main valve "
                    "if it is safe to reach and call a plumber. If someone has frostbite, "
                    "get indoors, do not rub the skin, and call local emergency services "
                    "for severe signs.",
                    ("nws-cold", "nws-cold-during"),
                )
            )
        elif temp <= DEFAULT_FROST_WARNING_C:
            out.append(
                _cue(
                    "frost-warning",
                    "warning",
                    "Frost warning",
                    "Frost can form when the air is at or below 5 C (41 F) before a hard "
                    "freeze. OffGrid's warning level is a conservative default, earlier "
                    "than freezing on purpose; it is not a manufacturer limit.",
                    "A clear night with a falling thermometer near 5 C (41 F), cold air "
                    "draining into a low spot, and a forecast of cold wind or clear sky.",
                    "Cover tender plants, bring hoses in, check that livestock have dry "
                    "shelter and unfrozen water, and check exposed pipes and outdoor "
                    "drains before the coldest hours.",
                    "If pipes leak or break, close the main valve if it is safe to reach "
                    "and call a plumber. If a person has pale or numb skin, get them "
                    "warm and call local emergency services for severe signs.",
                    ("nws-cold", "nws-cold-during"),
                )
            )

    wind_limit = config.get("wind_warn_mph")
    wind = latest.get("wind_mph")
    if isinstance(wind_limit, (int, float)) and isinstance(wind, (int, float)):
        if wind >= float(wind_limit):
            out.append(
                _cue(
                    "wind-limit",
                    "warning",
                    "Wind at your set limit",
                    "Strong wind can break limbs, lift loose objects and bring down power "
                    "lines. OffGrid has no default wind danger line; this cue uses the "
                    "limit you set.",
                    "Moving branches, loose items sliding or tumbling, dust in the air, "
                    "a rising wind reading, and any downed or sagging power line.",
                    "Secure loose items or bring them inside, park away from dead trees "
                    "and weak limbs, stay clear of downed power lines and report them, "
                    "and check the National Weather Service for wind watches and warnings.",
                    "If a power line is down, stay far away and call the local utility "
                    "emergency number or emergency services; do not touch the line or "
                    "anything touching it. Move to a sturdy building if high wind is "
                    "warned and call emergency services for any injury.",
                    ("nws-wind",),
                )
            )

    rain_values = [
        float(row["rain_mm"])
        for row in history[-12:]
        if isinstance(row.get("rain_mm"), (int, float))
    ]
    rain_recent = sum(rain_values) if rain_values else 0.0
    rain_now = latest.get("rain_mm")
    raining = (isinstance(rain_now, (int, float)) and float(rain_now) > 0) or rain_recent > 0
    trend = forecast(ws, 12)
    rain_possible = bool(trend.get("rain_expected"))

    if raining:
        out.append(
            _cue(
                "rain-recorded",
                "notice",
                "Rain recorded",
                "Wet roads, low crossings and washes can become dangerous quickly. Six "
                "inches of fast-moving flood water can knock over an adult, and it is "
                "never safe to drive or walk into flood water.",
                "Rain on the sensor or gauge, water running across a road or path, dirt "
                "or debris on the roadway, and a rise in a nearby ditch or wash.",
                "Check the National Weather Service for flood watches and warnings, move "
                "camp and vehicles to higher ground before water rises, and keep out of "
                "low crossings, washes and moving water.",
                "If someone is trapped by rising water or is swept away, call local "
                "emergency services immediately and do not enter the water to reach them.",
                ("nws-flood",),
            )
        )

    if _arroyo_notes(str(config.get("notes") or "")) and (raining or rain_possible):
        out.append(
            _cue(
                "arroyo-wash-watch",
                "critical",
                "Arroyo or wash watch",
                "An arroyo is a water-carved gully or normally dry creek bed. It can fill "
                "with fast-moving water very quickly from rain that fell miles away, even "
                "when your own spot is dry. One Arizona arroyo flash flood took only 58 "
                "seconds to develop. It is never safe to walk, swim or drive through "
                "swift water.",
                "Rain on the sensor or upstream clouds, a distant rumble or roaring sound, "
                "water starting to run in a wash, mud or debris across a road, and a dry "
                "creek bed that is no longer dry.",
                "Keep people, vehicles, tents and stock out of washes and low crossings. "
                "Move to higher ground now and check the National Weather Service for "
                "flash flood warnings. Never drive around a barrier or into water of "
                "unknown depth.",
                "If water is rising, someone is in a wash, or a person is swept away, "
                "call local emergency services immediately. Do not go into the water.",
                ("nws-arroyo", "nws-flood"),
            )
        )

    level = max((item["level"] for item in out), key=lambda name: LEVEL_RANK.get(name, 0), default="none")
    state["last_cues"] = [
        {
            "id": item["id"],
            "level": item["level"],
            "title": item["title"],
            "at": latest.get("at", ""),
        }
        for item in out
    ]
    state["last_level"] = level
    _save(ws, state)
    return out


def alerts(root: Any) -> List[Dict[str, Any]]:
    """Return active cues from the newest reading and recent history."""
    return cues(root)


def history(root: Any, limit: int = 20) -> List[Dict[str, Any]]:
    """Return recent local readings, newest last."""
    state = _load(Path(root).expanduser())
    try:
        size = int(limit)
    except (TypeError, ValueError):
        raise WeatherError("limit must be a whole number") from None
    if size < 1 or size > MAX_HISTORY:
        raise WeatherError(f"limit must be between 1 and {MAX_HISTORY}")
    return list(state["history"][-size:])


# ---------------------------------------------------------------------------
# plain text formatting
# ---------------------------------------------------------------------------
def format_status(data: Mapping[str, Any]) -> str:
    config = data.get("config") or {}
    lines = ["Weather station status"]
    if data.get("configured"):
        lines.append(
            f"- Device: {config.get('device')} | temperature point: "
            f"{config.get('temperature_point') or 'not set'} | wind point: "
            f"{config.get('wind_point') or 'not set'} | rain point: "
            f"{config.get('rain_point') or 'not set'}"
        )
    else:
        lines.append("- Not set up yet. Run: offgrid weather setup --device NAME --temperature-point POINT")
    if config.get("notes"):
        lines.append(f"- Site notes: {config.get('notes')}")
    if config.get("wind_warn_mph") is not None:
        lines.append(f"- Wind alert uses your limit: {config.get('wind_warn_mph'):g} mph")
    else:
        lines.append("- Wind alert: no limit set. Set --wind-warn-mph to get a cue.")
    lines.append(
        "- Frost defaults: warning at "
        f"{DEFAULT_FROST_WARNING_C:g} C, freeze danger at {DEFAULT_FROST_CRITICAL_C:g} C "
        "(OffGrid conservative defaults, earlier than freezing)."
    )
    latest = data.get("latest")
    if latest:
        lines.append(
            "- Latest reading: "
            f"temp {latest.get('temp_c') if latest.get('temp_c') is not None else 'unknown'} C, "
            f"humidity {latest.get('humidity_pct') if latest.get('humidity_pct') is not None else 'unknown'}%, "
            f"wind {latest.get('wind_mph') if latest.get('wind_mph') is not None else 'unknown'} mph, "
            f"rain {latest.get('rain_mm') if latest.get('rain_mm') is not None else 'unknown'} mm, "
            f"pressure {latest.get('pressure_hpa') if latest.get('pressure_hpa') is not None else 'unknown'} hPa "
            f"at {latest.get('at', '')}"
        )
    else:
        lines.append("- No readings saved yet.")
    lines.append(f"- Samples saved: {data.get('samples', 0)}")
    lines.append(f"- Hardware note: {HARDWARE_NOTE}")
    lines.append(f"- Forecast note: {LOCAL_TREND_NOTE}")
    return "\n".join(lines)


def format_forecast(data: Mapping[str, Any]) -> str:
    lines = ["Local weather trend estimate"]
    lines.append(f"- {data.get('summary')}")
    lines.append(f"- Samples used: {data.get('samples', 0)}")
    lines.append(f"- Note: {LOCAL_TREND_NOTE}")
    return "\n".join(lines)


def format_cues(items: List[Mapping[str, Any]]) -> str:
    if not items:
        return "No weather cues right now."
    lines: List[str] = []
    for item in items:
        lines.append(f"[{str(item.get('level', '')).upper()}] {item.get('title')}")
        lines.append(f"  What the hazard is: {item.get('why')}")
        lines.append(f"  How to recognize it: {item.get('recognize')}")
        lines.append(f"  Safe procedure: {item.get('safe_procedure')}")
        lines.append(f"  Stop and get help: {item.get('stop_and_get_help')}")
        for source in item.get("sources") or []:
            lines.append(
                f"  Source: {source.get('publisher')}, {source.get('title')} ({source.get('url')})"
            )
    return "\n".join(lines)


def format_history(items: List[Mapping[str, Any]]) -> str:
    if not items:
        return "No weather readings saved yet."
    lines: List[str] = []
    for row in items:
        lines.append(
            f"{row.get('at', '')} [{row.get('source', 'manual')}] "
            f"temp={row.get('temp_c') if row.get('temp_c') is not None else 'unknown'}C "
            f"humidity={row.get('humidity_pct') if row.get('humidity_pct') is not None else 'unknown'}% "
            f"wind={row.get('wind_mph') if row.get('wind_mph') is not None else 'unknown'}mph "
            f"rain={row.get('rain_mm') if row.get('rain_mm') is not None else 'unknown'}mm "
            f"pressure={row.get('pressure_hpa') if row.get('pressure_hpa') is not None else 'unknown'}hPa"
        )
    return "\n".join(lines)


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "status",
            "setup",
            "record",
            "sample",
            "run",
            "forecast",
            "alerts",
            "history",
            "sources",
        ],
        help="status, setup, record, sample, run, forecast, alerts, history or sources",
    )
    parser.add_argument("--device", default="", help="setup: device name in .offgrid/devices.json")
    parser.add_argument("--temperature-point", dest="temperature_point", default="", help="setup: temperature point")
    parser.add_argument("--humidity-point", dest="humidity_point", default="", help="setup: humidity point")
    parser.add_argument("--wind-point", dest="wind_point", default="", help="setup: wind point")
    parser.add_argument("--rain-point", dest="rain_point", default="", help="setup: rain or gauge point")
    parser.add_argument("--pressure-point", dest="pressure_point", default="", help="setup: pressure point")
    parser.add_argument("--note", default="", help="setup: site notes, such as a nearby arroyo or wash")
    parser.add_argument(
        "--wind-warn-mph",
        dest="wind_warn_mph",
        type=float,
        default=None,
        help="setup: your own wind alert limit in mph (no default is invented)",
    )
    parser.add_argument("--temp-c", dest="temp_c", type=float, default=None, help="record: temperature in C")
    parser.add_argument("--humidity", type=float, default=None, help="record: relative humidity percent")
    parser.add_argument("--wind-mph", dest="wind_mph", type=float, default=None, help="record: wind speed in mph")
    parser.add_argument("--rain-mm", dest="rain_mm", type=float, default=None, help="record: rain in mm")
    parser.add_argument("--pressure-hpa", dest="pressure_hpa", type=float, default=None, help="record: pressure in hPa")
    parser.add_argument("--limit", type=int, default=20, help="history: number of readings")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def handle_cli(args: argparse.Namespace) -> int:
    ws = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    try:
        ws.mkdir(parents=True, exist_ok=True)
        if action == "setup":
            config = configure(
                ws,
                device=args.device,
                temperature_point=args.temperature_point,
                humidity_point=args.humidity_point,
                wind_point=args.wind_point,
                rain_point=args.rain_point,
                pressure_point=args.pressure_point,
                notes=args.note,
                wind_warn_mph=args.wind_warn_mph,
            )
            if as_json:
                _print_json(config)
            else:
                print("Weather station is set up.")
                print(
                    "Add a reading with: offgrid weather record --temp-c 4 "
                    "or sample sensors with: offgrid weather run"
                )
                print(
                    "Wind alerts only use a limit you set; frost defaults are "
                    f"{DEFAULT_FROST_WARNING_C:g} C warning and {DEFAULT_FROST_CRITICAL_C:g} C danger."
                )
            return 0
        if action == "record":
            sample_row = record(
                ws,
                temp_c=args.temp_c,
                humidity_pct=args.humidity,
                wind_mph=args.wind_mph,
                rain_mm=args.rain_mm,
                pressure_hpa=args.pressure_hpa,
            )
            if as_json:
                _print_json(sample_row)
            else:
                print(f"Saved reading at {sample_row['at']}.")
            return 0
        if action in ("sample", "run"):
            sample_row = sample(ws)
            if action == "sample":
                if as_json:
                    _print_json(sample_row)
                else:
                    print(f"Sampled sensors at {sample_row['at']}.")
                return 0
            items = cues(ws)
            trend = forecast(ws)
            for item in items:
                if item["level"] in ("warning", "critical"):
                    _log(
                        ws,
                        "alert",
                        item["title"],
                        item["why"],
                        cue=item["id"],
                        level=item["level"],
                    )
                    break
            if as_json:
                _print_json(
                    {
                        "reading": sample_row,
                        "forecast": trend,
                        "cues": items,
                        "sources": sources(),
                    }
                )
            else:
                print(format_cues(items))
                print("")
                print(format_forecast(trend))
            return 1 if any(item["level"] in ("warning", "critical") for item in items) else 0
        if action == "forecast":
            trend = forecast(ws, window=args.limit if args.limit and args.limit >= 2 else 12)
            if as_json:
                _print_json(trend)
            else:
                print(format_forecast(trend))
            return 0
        if action == "alerts":
            items = cues(ws)
            if as_json:
                _print_json({"cues": items, "sources": sources()})
            else:
                print(format_cues(items))
            return 1 if any(item["level"] in ("warning", "critical") for item in items) else 0
        if action == "history":
            rows = history(ws, limit=args.limit)
            if as_json:
                _print_json({"history": rows, "count": len(rows)})
            else:
                print(format_history(rows))
            return 0
        if action == "sources":
            rows = sources()
            if as_json:
                _print_json({"sources": rows})
            else:
                for row in rows:
                    print(
                        f"- {row['publisher']}, {row['title']} ({row['url']}): {row['supports']}"
                    )
            return 0
        data = status(ws)
        if as_json:
            _print_json(data)
        else:
            print(format_status(data))
        return 0
    except (WeatherError, OSError) as exc:
        print(f"Weather station could not finish: {exc}")
        return 2
