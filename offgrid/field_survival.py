"""Heat and cold survival coach with sourced thresholds.

This is a small local guide for hot and cold conditions.  It uses the
National Weather Service heat index and wind chill formulas and the published
NWS risk and frostbite bands.  It does not call a weather service, does not
read sensors, and does not store a profile.

Honest limits:

* This is general guidance, not medical advice.  Call local emergency
  services for severe signs, and follow dispatcher instructions.
* Readings are what you enter.  No weather feed or sensor hardware is used.
* Heat index is only reported when humidity is given and the air temperature
  is at least 80 F.  Wind chill is only reported when the air temperature is
  at most 50 F and the wind is above 3 mph.
* Every warning names the source for its claim.  No threshold is invented.
"""

from __future__ import annotations

import argparse
import json
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_sources import source_records

LEVEL_RANK = {"none": 0, "notice": 1, "warning": 2, "critical": 3}

HEAT_BANDS: Tuple[Dict[str, Any], ...] = (
    {
        "min_f": 80.0,
        "max_f": 90.0,
        "level": "notice",
        "title": "Very warm",
        "band": "80-90 F",
        "source_ids": ("nws-heat-risk", "nws-heat"),
    },
    {
        "min_f": 90.0,
        "max_f": 105.0,
        "level": "warning",
        "title": "Hot",
        "band": "90-105 F",
        "source_ids": ("nws-heat-risk", "nws-heat"),
    },
    {
        "min_f": 105.0,
        "max_f": 130.0,
        "level": "critical",
        "title": "Very hot",
        "band": "105-130 F",
        "source_ids": ("nws-heat-risk", "nws-heat"),
    },
    {
        "min_f": 130.0,
        "max_f": None,
        "level": "critical",
        "title": "Extremely hot",
        "band": "130 F or higher",
        "source_ids": ("nws-heat-risk", "nws-heat"),
    },
)

WIND_CHILL_BANDS: Tuple[Dict[str, Any], ...] = (
    {
        "max_f": -60.0,
        "level": "critical",
        "title": "Frostbite danger (about 5 minutes)",
        "band": "-60 F wind chill or lower",
        "minutes": 5,
        "source_ids": ("nws-windchill", "nws-cold", "nws-cold-during", "nws-hypothermia"),
    },
    {
        "max_f": -35.0,
        "level": "critical",
        "title": "Frostbite danger (about 10 minutes)",
        "band": "-35 to -60 F wind chill",
        "minutes": 10,
        "source_ids": ("nws-windchill", "nws-cold", "nws-cold-during", "nws-hypothermia"),
    },
    {
        "max_f": -15.0,
        "level": "warning",
        "title": "Frostbite risk (about 30 minutes)",
        "band": "-15 to -35 F wind chill",
        "minutes": 30,
        "source_ids": ("nws-windchill", "nws-cold", "nws-cold-during", "nws-hypothermia"),
    },
)

# Thresholds used by the source text, kept here so tests can check them.
HYPOTHERMIA_BODY_TEMP_C = 35.0  # 95 F, NWS cold weather guidance
HEAT_INDEX_MIN_TEMP_F = 80.0
WIND_CHILL_MAX_TEMP_F = 50.0
WIND_CHILL_MIN_WIND_MPH = 3.0
FREEZING_TEMP_F = 32.0

HEAT_ALERT_IDS = ("heat-band", "co")
COLD_ALERT_IDS = ("cold-band", "wet-cold", "hypothermia", "co")

NOTE = (
    "This is general guidance, not medical advice. Call local emergency "
    "services for severe signs and follow dispatcher instructions. Readings "
    "are what you entered; no weather feed or sensor is used."
)


class SurvivalError(ValueError):
    """A heat or cold input was missing or outside a usable range."""


def _round1(value: float) -> float:
    return round(float(value), 1)


def heat_index_f(temp_f: float, humidity_pct: float) -> float:
    """Return the NWS heat index in Fahrenheit (Rothfusz regression).

    Below 80 F the heat index is not defined by NWS guidance, so the air
    temperature is returned instead and callers must mark it not applicable.
    """
    t = float(temp_f)
    rh = float(humidity_pct)
    if t < HEAT_INDEX_MIN_TEMP_F:
        return _round1(t)
    hi = (
        -42.379
        + 2.04901523 * t
        + 10.14333127 * rh
        - 0.22475541 * t * rh
        - 0.00683783 * t * t
        - 0.05481717 * rh * rh
        + 0.00122874 * t * t * rh
        + 0.00085282 * t * rh * rh
        - 0.00000199 * t * t * rh * rh
    )
    if rh < 13.0 and 80.0 <= t <= 112.0:
        hi -= ((13.0 - rh) / 4.0) * math.sqrt((17.0 - abs(t - 95.0)) / 17.0)
    elif rh > 85.0 and 80.0 <= t <= 87.0:
        hi += ((rh - 85.0) / 10.0) * ((87.0 - t) / 5.0)
    return _round1(hi)


def wind_chill_f(temp_f: float, wind_mph: float) -> float:
    """Return the NWS wind chill in Fahrenheit, or air temp when not defined."""
    t = float(temp_f)
    v = float(wind_mph)
    if t > WIND_CHILL_MAX_TEMP_F or v <= WIND_CHILL_MIN_WIND_MPH:
        return _round1(t)
    v16 = v ** 0.16
    return _round1(35.74 + 0.6215 * t - 35.75 * v16 + 0.4275 * t * v16)


def _heat_band(value_f: float) -> Optional[Mapping[str, Any]]:
    for band in HEAT_BANDS:
        if value_f >= band["min_f"] and (
            band["max_f"] is None or value_f < band["max_f"]
        ):
            return band
    return None


def _cold_band(wind_chill: float) -> Optional[Mapping[str, Any]]:
    if wind_chill <= -60.0:
        return WIND_CHILL_BANDS[0]
    if wind_chill <= -35.0:
        return WIND_CHILL_BANDS[1]
    if wind_chill <= -15.0:
        return WIND_CHILL_BANDS[2]
    return None


def _alert(
    alert_id: str,
    level: str,
    title: str,
    why: str,
    recognize: str,
    safe_procedure: Sequence[str],
    stop_and_get_help: str,
    source_ids: Sequence[str],
) -> Dict[str, Any]:
    return {
        "id": alert_id,
        "level": level,
        "title": title,
        "why": why,
        "recognize": recognize,
        "safe_procedure": list(safe_procedure),
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


def _heat_alert(value_f: float, band: Mapping[str, Any], temp_f: float) -> Dict[str, Any]:
    level = str(band["level"])
    title = str(band["title"])
    band_text = str(band["band"])
    sunny = (
        " The heat index is for shady locations; full sunshine can raise it by "
        "up to 15 F."
        if level in ("warning", "critical")
        else ""
    )
    why = (
        f"The heat index is about {value_f:.1f} F ({band_text}).{sunny} "
        "Heat can lead to heat-related illness or make existing health "
        "conditions worse."
    )
    recognize = (
        "Watch for heavy sweating or hot dry skin, weakness, dizziness, "
        "headache, nausea, muscle cramps, confusion, slurred speech, or "
        "fainting. Thirst and dark urine can be early signs of trouble."
    )
    if level == "critical":
        procedure = [
            "Call local emergency services now if someone has confusion, fainting, hot dry skin, or trouble staying awake.",
            "Move to a cooler or shaded place with airflow and loosen extra clothing.",
            "Cool the person with cool water, wet cloths or a fan while waiting for help. Do not leave them alone.",
            "Do not give alcohol or large amounts of caffeine. Small sips of water only if the person is fully awake.",
        ]
        stop = (
            "Stop and call local emergency services for confusion, fainting, "
            "very hot skin, vomiting, or trouble breathing. Follow dispatcher "
            "instructions."
        )
    elif level == "warning":
        procedure = [
            "Move to shade or a cooler space and rest.",
            "Drink water regularly. Avoid alcohol and heavy activity.",
            "Check on older adults, young children and anyone who works or lives alone.",
            "Plan outdoor work for cooler hours and take breaks.",
        ]
        stop = (
            "Stop activity and get help if someone feels faint, vomits, gets "
            "confused, or stops sweating in high heat. Call local emergency "
            "services for severe signs."
        )
    else:
        procedure = [
            "Drink water regularly and take breaks in shade.",
            "Watch for heat illness signs during activity.",
        ]
        stop = (
            "Stop and get help if someone feels dizzy, weak, confused or sick "
            "in the heat. Call local emergency services for severe signs."
        )
    return _alert(
        "heat-band",
        level,
        title,
        why,
        recognize,
        procedure,
        stop,
        band["source_ids"],
    )


def _cold_alert(
    level: str,
    title: str,
    why: str,
    source_ids: Sequence[str],
    notice_only: bool = False,
) -> Dict[str, Any]:
    if notice_only:
        procedure = [
            "Cover exposed skin such as fingers, ears, nose and cheeks.",
            "Wear layers and change out of wet clothing.",
            "Limit time outdoors and warm up indoors often.",
        ]
    else:
        procedure = [
            "Get indoors or into a warm shelter as soon as possible.",
            "Cover exposed skin; add layers and change out of wet clothing.",
            "Warm frostbitten skin slowly with warm, not hot, water or body heat. Do not rub or massage it.",
            "Do not walk on frostbitten feet and do not break blisters.",
        ]
    recognize = (
        "Frostbite: white or pale skin, numbness or loss of feeling in "
        "fingers, toes, ears or nose. Hypothermia: uncontrollable shivering, "
        "memory loss, confusion, slurred speech, drowsiness or exhaustion."
    )
    stop = (
        "Stop and get medical help at once for white or pale numb skin, "
        "blisters, confusion, slurred speech or when shivering stops. Call "
        "local emergency services for severe signs; warm the body core first "
        "and slowly."
    )
    return _alert("cold-band", level, title, why, recognize, procedure, stop, source_ids)


def _parse_temp_f(temp_c: Any, temp_f: Any) -> Tuple[float, float]:
    if temp_c is None and temp_f is None:
        raise SurvivalError("give a temperature with --temp-c or --temp-f")
    if temp_c is not None and temp_f is not None:
        raise SurvivalError("give only one of --temp-c or --temp-f")
    if temp_c is not None:
        if isinstance(temp_c, bool):
            raise SurvivalError("temperature must be a number")
        try:
            c = float(temp_c)
        except (TypeError, ValueError):
            raise SurvivalError("temperature must be a number") from None
        if c != c or c < -100.0 or c > 70.0:
            raise SurvivalError("temperature must be between -100 and 70 C")
        return c, c * 9.0 / 5.0 + 32.0
    if isinstance(temp_f, bool):
        raise SurvivalError("temperature must be a number")
    try:
        f = float(temp_f)
    except (TypeError, ValueError):
        raise SurvivalError("temperature must be a number") from None
    if f != f or f < -150.0 or f > 160.0:
        raise SurvivalError("temperature must be between -150 and 160 F")
    return (f - 32.0) * 5.0 / 9.0, f


def _check_optional_number(value: Any, label: str, low: float, high: float) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool):
        raise SurvivalError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SurvivalError(f"{label} must be a number") from None
    if number != number or number < low or number > high:
        raise SurvivalError(f"{label} must be between {low:g} and {high:g}")
    return number


def _overall_level(alerts: Sequence[Mapping[str, Any]]) -> str:
    level = "none"
    for alert in alerts:
        item = str(alert.get("level") or "none")
        if LEVEL_RANK.get(item, 0) > LEVEL_RANK.get(level, 0):
            level = item
    return level


def assess(
    *,
    temp_c: Any = None,
    temp_f: Any = None,
    humidity_pct: Any = None,
    wind_mph: Any = None,
    body_temp_c: Any = None,
    indoor_fuel_heater: bool = False,
    wet: bool = False,
    clock: Any = None,
) -> Dict[str, Any]:
    """Assess heat and cold conditions and return sourced alerts."""
    c_value, f_value = _parse_temp_f(temp_c, temp_f)
    humidity = _check_optional_number(humidity_pct, "humidity", 0.0, 100.0)
    wind = _check_optional_number(wind_mph, "wind speed", 0.0, 300.0)
    body = _check_optional_number(body_temp_c, "body temperature", 20.0, 45.0)

    alerts: List[Dict[str, Any]] = []
    heat_info: Dict[str, Any] = {
        "applicable": False,
        "value_f": None,
        "band": "",
        "level": "none",
        "note": "",
    }
    if humidity is None:
        heat_info["note"] = (
            "Humidity was not given, so the heat index is unknown. Air "
            "temperature alone is not the heat index."
        )
    elif f_value < HEAT_INDEX_MIN_TEMP_F:
        heat_info["note"] = (
            "Heat index is not used below 80 F by NWS guidance; air "
            f"temperature is {f_value:.1f} F."
        )
    else:
        hi = heat_index_f(f_value, humidity)
        band = _heat_band(hi)
        if band is not None:
            heat_info.update(
                applicable=True,
                value_f=hi,
                band=str(band["band"]),
                level=str(band["level"]),
                note=(
                    "Heat index from the NWS Rothfusz regression. Values are "
                    "for shade; full sun can add up to 15 F."
                ),
            )
            alerts.append(_heat_alert(hi, band, f_value))

    cold_info: Dict[str, Any] = {
        "applicable": False,
        "value_f": None,
        "band": "",
        "level": "none",
        "note": "",
    }
    air_freezing = f_value <= FREEZING_TEMP_F
    if wind is not None and f_value <= WIND_CHILL_MAX_TEMP_F and wind > WIND_CHILL_MIN_WIND_MPH:
        wc = wind_chill_f(f_value, wind)
        band = _cold_band(wc)
        cold_info.update(
            applicable=True,
            value_f=wc,
            band=str(band["band"]) if band else "above frostbite band",
            level=str(band["level"]) if band else "none",
            note="Wind chill from the NWS formula.",
        )
        if band is not None:
            minutes = int(band["minutes"])
            why = (
                f"The wind chill is about {wc:.1f} F ({band['band']}). "
                f"Exposed skin can freeze in about {minutes} minutes, and "
                "hypothermia is a risk with longer exposure."
            )
            alerts.append(
                _cold_alert(str(band["level"]), str(band["title"]), why, band["source_ids"])
            )
        elif air_freezing:
            alerts.append(
                _cold_alert(
                    "notice",
                    "Freezing; cover exposed skin",
                    (
                        f"The air temperature is {f_value:.1f} F with wind "
                        f"{wind:.1f} mph. Wind chill is {wc:.1f} F, above the "
                        "NWS frostbite bands, but freezing conditions still "
                        "threaten exposed skin."
                    ),
                    ("nws-cold", "nws-cold-during"),
                    notice_only=True,
                )
            )
        else:
            cold_info["note"] = (
                f"Air temperature is {f_value:.1f} F; wind chill is {wc:.1f} F "
                "and no frostbite band applies."
            )
    else:
        if wind is None:
            cold_info["note"] = (
                "Wind speed was not given, so wind chill is unknown. Cover "
                "exposed skin in freezing conditions."
            )
        else:
            cold_info["note"] = (
                "Wind chill is only used at or below 50 F with wind above "
                "3 mph."
            )
        if air_freezing:
            why = (
                f"The air temperature is {f_value:.1f} F, at or below "
                "freezing. Wind chill is unknown or not applied, so cover "
                "exposed skin and watch for frostbite."
            )
            alerts.append(
                _cold_alert(
                    "notice",
                    "Freezing; wind chill unknown",
                    why,
                    ("nws-cold", "nws-cold-during"),
                    notice_only=True,
                )
            )

    if wet and f_value <= WIND_CHILL_MAX_TEMP_F:
        alerts.append(
            _alert(
                "wet-cold",
                "notice",
                "Wet clothing makes cold worse",
                "Wet clothing pulls heat away from the body faster and raises "
                "the risk of hypothermia in cold conditions.",
                "Check for wet clothes, socks, gloves or hair after rain, "
                "sweat, snow or crossing water.",
                [
                    "Change into dry clothing as soon as you can.",
                    "Get out of wind and into shelter.",
                    "Watch for shivering, confusion and slurred speech.",
                ],
                (
                    "Stop and get help if someone cannot stop shivering, "
                    "becomes confused or sleepy, or has slurred speech. Call "
                    "local emergency services for severe signs."
                ),
                ("nws-cold", "nws-cold-during", "nws-hypothermia"),
            )
        )

    if body is not None and body < HYPOTHERMIA_BODY_TEMP_C:
        alerts.append(
            _alert(
                "hypothermia",
                "critical",
                "Hypothermia",
                (
                    f"Body temperature is {body:.1f} C "
                    f"({body * 9.0 / 5.0 + 32.0:.1f} F), below the 95 F "
                    "(35 C) line the NWS uses for hypothermia. Hypothermia "
                    "can be fatal."
                ),
                (
                    "Uncontrollable shivering, memory loss, disorientation, "
                    "incoherent or slurred speech, drowsiness and exhaustion. "
                    "Get medical attention immediately."
                ),
                [
                    "Call local emergency services now.",
                    "Get the person out of the cold, remove wet clothing and use dry blankets or clothing.",
                    "Warm the body core first and slowly; cover the head and neck.",
                    "Do not give alcohol, drugs, coffee or hot drinks; warm broth or food is better if the person is alert.",
                ],
                (
                    "Stop and call local emergency services for a low body "
                    "temperature, confusion, slurred speech, slow breathing or "
                    "when shivering stops. Follow dispatcher instructions."
                ),
                ("nws-hypothermia", "nws-cold-during", "nws-cold"),
            )
        )

    if indoor_fuel_heater:
        alerts.append(
            _alert(
                "co",
                "critical",
                "Carbon monoxide danger from an indoor fuel-burning heater or generator",
                (
                    "Carbon monoxide (CO) is an invisible, odorless gas that "
                    "can kill. Generators, grills, camp stoves and unvented "
                    "fuel-burning heaters must never run indoors or in an "
                    "enclosed space."
                ),
                (
                    "Headache, dizziness, nausea, weakness, chest pain, "
                    "confusion, drowsiness or fainting in more than one person "
                    "or pet. Anyone can be affected while asleep."
                ),
                [
                    "Stop the heater or generator if it is safe to reach it, and get everyone into fresh outdoor air now.",
                    "Call local emergency services. Do not re-enter until responders say it is safe.",
                    "Do not run the heater or generator indoors, in a garage, or near doors, windows or vents.",
                    "Use a battery-powered or battery-backup CO alarm and test it as the maker directs.",
                ],
                (
                    "Stop and call local emergency services if anyone has "
                    "headache, dizziness, nausea, confusion, drowsiness or "
                    "trouble breathing. Move to fresh air first if you can do "
                    "so safely."
                ),
                ("cdc-co", "cpsc-generator"),
            )
        )

    actions: List[str] = []
    if any(a["id"] == "heat-band" for a in alerts):
        actions.extend(
            [
                "Move to shade or a cool room and rest.",
                "Drink water regularly; skip alcohol and heavy activity.",
                "Check on people who live or work alone and on older adults and young children.",
            ]
        )
    if any(a["id"] in ("cold-band", "wet-cold", "hypothermia") for a in alerts):
        actions.extend(
            [
                "Get out of wind and into warm shelter; change into dry clothes.",
                "Cover exposed skin and warm frostbitten skin slowly with warm, not hot, water. Do not rub.",
                "Warm the body core first if someone is very cold or confused; call emergency services.",
            ]
        )
    if any(a["id"] == "co" for a in alerts):
        actions.append("Move to fresh air and call local emergency services; never run fuel-burning devices indoors.")

    used_ids: List[str] = []
    for alert in alerts:
        for source in alert["sources"]:
            if source["id"] not in used_ids:
                used_ids.append(source["id"])

    return {
        "level": _overall_level(alerts),
        "temp_c": round(c_value, 1),
        "temp_f": round(f_value, 1),
        "heat": heat_info,
        "cold": cold_info,
        "alerts": alerts,
        "actions": actions,
        "sources": source_records(used_ids),
        "note": NOTE,
    }


def _filter_result(result: Mapping[str, Any], mode: str) -> Dict[str, Any]:
    keep = HEAT_ALERT_IDS if mode == "heat" else COLD_ALERT_IDS
    filtered = dict(result)
    alerts = [dict(a) for a in result.get("alerts", []) if a.get("id") in keep]
    filtered["alerts"] = alerts
    filtered["level"] = _overall_level(alerts)
    used_ids: List[str] = []
    for alert in alerts:
        for source in alert.get("sources", []):
            if source["id"] not in used_ids:
                used_ids.append(source["id"])
    filtered["sources"] = source_records(used_ids)
    filtered["actions"] = [
        action
        for action in result.get("actions", [])
        if (mode == "heat" and ("shade" in action or "water" in action or "CO" in action or "fresh air" in action or "cool" in action))
        or (mode == "cold" and ("shelter" in action or "frostbitten" in action or "core" in action or "CO" in action or "fresh air" in action or "dry" in action))
    ]
    return filtered


def sources() -> List[Dict[str, str]]:
    """Return the official source records used by this coach."""
    return source_records(
        (
            "nws-heat",
            "nws-heat-risk",
            "nws-cold",
            "nws-cold-during",
            "nws-windchill",
            "nws-hypothermia",
            "cdc-co",
            "cpsc-generator",
        )
    )


def format_result(result: Mapping[str, Any]) -> str:
    """Format one assessment in plain language."""
    lines = [
        f"Heat and cold check: {result.get('temp_c')} C / {result.get('temp_f')} F. Level: {result.get('level')}.",
    ]
    heat = result.get("heat") or {}
    cold = result.get("cold") or {}
    if heat.get("applicable"):
        lines.append(
            f"Heat index: {heat.get('value_f')} F ({heat.get('band')}), level {heat.get('level')}."
        )
    elif heat.get("note"):
        lines.append("Heat: " + str(heat.get("note")))
    if cold.get("applicable"):
        lines.append(
            f"Wind chill: {cold.get('value_f')} F ({cold.get('band')}), level {cold.get('level')}."
        )
    elif cold.get("note"):
        lines.append("Cold: " + str(cold.get("note")))
    for alert in result.get("alerts", []):
        lines.append("")
        lines.append(f"[{str(alert.get('level')).upper()}] {alert.get('title')}")
        lines.append("Why: " + str(alert.get("why")))
        lines.append("How to spot it: " + str(alert.get("recognize")))
        lines.append("Safe steps:")
        for step in alert.get("safe_procedure", []):
            lines.append(f"  - {step}")
        lines.append("Stop and get help: " + str(alert.get("stop_and_get_help")))
        for source in alert.get("sources", []):
            lines.append(
                f"Source: {source.get('publisher')}, {source.get('title')} ({source.get('url')})"
            )
    if not result.get("alerts"):
        lines.append("No heat or cold warning from the values you gave.")
    if result.get("actions"):
        lines.append("")
        lines.append("Actions:")
        for action in result.get("actions", []):
            lines.append(f"  - {action}")
    lines.append("")
    lines.append(str(result.get("note") or NOTE))
    return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="assess",
        choices=["assess", "heat", "cold", "sources"],
        help="assess both, heat only, cold only, or show sources",
    )
    parser.add_argument("--temp-c", dest="temp_c", type=float, default=None, help="air temperature in C")
    parser.add_argument("--temp-f", dest="temp_f", type=float, default=None, help="air temperature in F")
    parser.add_argument("--humidity", type=float, default=None, help="relative humidity percent for heat index")
    parser.add_argument("--wind-mph", dest="wind_mph", type=float, default=None, help="wind speed in mph for wind chill")
    parser.add_argument("--body-temp-c", dest="body_temp_c", type=float, default=None, help="body temperature in C, if measured")
    parser.add_argument("--indoor-fuel-heater", dest="indoor_fuel_heater", action="store_true", help="a fuel-burning heater or generator is running indoors")
    parser.add_argument("--wet", action="store_true", help="clothing or body is wet in cold conditions")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="accepted for consistency; this coach stores nothing")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: argparse.Namespace) -> int:
    action = getattr(args, "action", "assess") or "assess"
    as_json = bool(getattr(args, "json", False))
    try:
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
        result = assess(
            temp_c=args.temp_c,
            temp_f=args.temp_f,
            humidity_pct=args.humidity,
            wind_mph=args.wind_mph,
            body_temp_c=args.body_temp_c,
            indoor_fuel_heater=bool(args.indoor_fuel_heater),
            wet=bool(args.wet),
        )
        if action in ("heat", "cold"):
            result = _filter_result(result, action)
        if as_json:
            _print_json(result)
        else:
            print(format_result(result))
        return 1 if result.get("level") in ("warning", "critical") else 0
    except (SurvivalError, OSError) as exc:
        print(f"Heat and cold check could not finish: {exc}")
        return 2
