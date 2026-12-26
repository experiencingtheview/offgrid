"""Shade and shelter designer: approximate sun paths and passive cooling.

This is a local planning helper only.  It uses a simple standard solar
declination and hour-angle formula to estimate sun elevation, azimuth and
shadow length for shade planning.  It is not a navigation tool, not a survey,
and not a solar-panel engineering tool.  Real trees, buildings and hills
change the shade.  No network, weather feed or cloud is used.
"""

from __future__ import annotations

import json
import math
import uuid
from datetime import date as _date
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILE = "shade.json"
SCHEMA_VERSION = 1
MAX_DESIGNS = 200
MAX_TEXT = 240

LIMITS = (
    "Sun positions and shadows are approximate planning estimates from a "
    "simple solar formula, not navigation, surveying or solar-panel "
    "engineering. Real trees and buildings change the shade. No cloud, "
    "weather feed or site survey is used."
)

OPENINGS = ("north", "south", "east", "west", "northeast", "northwest", "southeast", "southwest")


class ShadeError(ValueError):
    """A shade design or sun input was not valid."""


def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    return " ".join(str(value or "").split())[:limit]


def _number(value: Any, label: str, low: float, high: float) -> float:
    if isinstance(value, bool):
        raise ShadeError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ShadeError(f"{label} must be a number") from None
    if not math.isfinite(number) or number < low or number > high:
        raise ShadeError(f"{label} must be between {low:g} and {high:g}")
    return number


def _parse_date(value: Any) -> _date:
    text = str(value or "").strip()
    try:
        return _date.fromisoformat(text)
    except (TypeError, ValueError):
        raise ShadeError("date must use YYYY-MM-DD") from None


def _parse_time(value: Any) -> float:
    text = str(value or "").strip()
    parts = text.split(":")
    if len(parts) != 2:
        raise ShadeError("time must use 24-hour HH:MM")
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except (TypeError, ValueError):
        raise ShadeError("time must use 24-hour HH:MM") from None
    if minute < 0 or minute > 59 or hour < 0 or hour > 23:
        raise ShadeError("time must use 24-hour HH:MM")
    return hour + minute / 60.0


def _hhmm(value: float) -> str:
    minutes = int(round((value % 24.0) * 60.0)) % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _day_of_year(day: _date) -> int:
    return day.timetuple().tm_yday


def _declination_deg(day: _date) -> float:
    n = _day_of_year(day)
    return 23.44 * math.sin(math.radians(360.0 / 365.0 * (284 + n)))


def _safety() -> Dict[str, Any]:
    return {
        "why": (
            "Heat can be very taxing on the body and can lead to heat-related "
            "illness or make existing health conditions worse; some people are "
            "more at risk than others (NWS). Cold nights also need safe shelter "
            "and safe heating."
        ),
        "recognize": (
            "A shelter or sleeping area with little shade, poor airflow, hot "
            "surfaces or no safe cooling. Do not try to diagnose heat illness. "
            "Weakness, dizziness, confusion or fainting are reasons to get help."
        ),
        "safe_procedure": (
            "Plan shade for west and south openings, use cross-ventilation when "
            "it is safe, close shades during a hot day, and keep drinking water "
            "nearby. Never leave people or pets in a parked car. Never use a gas "
            "stove, oven, charcoal grill or generator indoors for heat; use a "
            "generator only outdoors and at least 20 feet from doors, windows "
            "and attached garages. Move to a cooler or warmer safe place when "
            "needed and follow local officials."
        ),
        "stop_and_get_help": (
            "Call local emergency services for severe heat or cold illness, "
            "confusion, fainting or trouble breathing. Never delay help to "
            "finish a shelter project. Never leave people or pets in a parked car."
        ),
        "sources": source_records(
            ["nws-heat", "nws-heat-risk", "nws-cold", "ready-shelter", "ready-plan"]
        ),
    }


def _state_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / STATE_FILE


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state: Dict[str, Any] = {"version": SCHEMA_VERSION, "designs": []}
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    rows = raw.get("designs") if isinstance(raw.get("designs"), list) else []
    state["designs"] = [dict(row) for row in rows if isinstance(row, Mapping)][-MAX_DESIGNS:]
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise ShadeError("the shade state path is not safe to write")
    write_private_json(
        root,
        path,
        {
            "version": SCHEMA_VERSION,
            "designs": list(state.get("designs") or [])[-MAX_DESIGNS:],
        },
        error_cls=ShadeError,
        invalid_message="the shade state path is not safe to write",
        failure_prefix="the shade state could not be saved",
    )


class ShadeDesigner:
    """Approximate sun path, shadow and passive cooling planner."""

    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    def _now(self) -> str:
        return utc_stamp(self.clock)

    def _log(self, category: str, title: str, detail: str = "", **meta: Any) -> None:
        try:
            log_record(self.root, category, "shade", title, detail, meta=meta or None, clock=self.clock)
        except FieldLogError:
            pass

    # -- sun and shadow ----------------------------------------------------
    def sun_position(
        self,
        lat: Any,
        lon: Any,
        date: Any,
        time: Any,
        *,
        utc_offset_hours: Any = 0,
    ) -> Dict[str, Any]:
        latitude = _number(lat, "latitude", -90.0, 90.0)
        longitude = _number(lon, "longitude", -180.0, 180.0)
        offset = _number(utc_offset_hours, "UTC offset", -14.0, 14.0)
        day = _parse_date(date)
        clock_hours = _parse_time(time)
        decl = _declination_deg(day)
        solar_time = clock_hours + longitude / 15.0 - offset
        hour_angle = 15.0 * (solar_time - 12.0)
        lat_r = math.radians(latitude)
        dec_r = math.radians(decl)
        ha_r = math.radians(hour_angle)
        sin_el = math.sin(lat_r) * math.sin(dec_r) + math.cos(lat_r) * math.cos(dec_r) * math.cos(ha_r)
        sin_el = max(-1.0, min(1.0, sin_el))
        elevation = math.degrees(math.asin(sin_el))
        cos_el = math.cos(math.radians(elevation))
        denom = cos_el * math.cos(lat_r)
        if abs(denom) < 1e-9:
            azimuth = 180.0
        else:
            cos_az = (math.sin(dec_r) - sin_el * math.sin(lat_r)) / denom
            cos_az = max(-1.0, min(1.0, cos_az))
            azimuth = math.degrees(math.acos(cos_az))
            if hour_angle > 0:
                azimuth = 360.0 - azimuth
        azimuth = azimuth % 360.0
        noon = 12.0 - longitude / 15.0 + offset
        return {
            "lat": round(latitude, 5),
            "lon": round(longitude, 5),
            "date": day.isoformat(),
            "time": _hhmm(clock_hours),
            "utc_offset_hours": round(offset, 2),
            "elevation_deg": round(elevation, 2),
            "azimuth_deg": round(azimuth, 2),
            "is_day": elevation > 0.0,
            "solar_noon_local": _hhmm(noon),
            "note": "Approximate sun position for shade planning only, not navigation.",
        }

    def shadow(
        self,
        lat: Any,
        lon: Any,
        date: Any,
        time: Any,
        *,
        object_height_ft: Any = 8.0,
        utc_offset_hours: Any = 0,
    ) -> Dict[str, Any]:
        height = _number(object_height_ft, "object height", 0.1, 200.0)
        sun = self.sun_position(lat, lon, date, time, utc_offset_hours=utc_offset_hours)
        elevation = float(sun["elevation_deg"])
        if elevation <= 0.0:
            return {
                "elevation_deg": elevation,
                "azimuth_deg": sun["azimuth_deg"],
                "shadow_length_ft": 0.0,
                "shadow_direction_deg": None,
                "is_day": False,
                "note": "Sun is below the horizon; no sun shadow.",
            }
        elevation = max(elevation, 0.1)
        length = height / math.tan(math.radians(elevation))
        capped = False
        if length > 10000.0:
            length = 10000.0
            capped = True
        direction = (float(sun["azimuth_deg"]) + 180.0) % 360.0
        note = "Approximate shadow. Real trees, walls and hills change it."
        if capped:
            note += " Shadow is very long at this low sun angle and was capped at 10,000 feet."
        return {
            "elevation_deg": elevation,
            "azimuth_deg": sun["azimuth_deg"],
            "shadow_length_ft": round(length, 2),
            "shadow_direction_deg": round(direction, 2),
            "is_day": True,
            "note": note,
        }

    # -- designs -----------------------------------------------------------
    def design(
        self,
        name: Any,
        *,
        lat: Any,
        lon: Any,
        opening: Any = "south",
        overhang_ft: Any = 2.0,
        summer_date: Any = "2026-06-21",
        winter_date: Any = "2026-12-21",
        utc_offset_hours: Any = 0,
        note: Any = "",
    ) -> Dict[str, Any]:
        clean_name = _clean(name, 120)
        if not clean_name:
            raise ShadeError("give the shade design a short name")
        latitude = _number(lat, "latitude", -90.0, 90.0)
        longitude = _number(lon, "longitude", -180.0, 180.0)
        offset = _number(utc_offset_hours, "UTC offset", -14.0, 14.0)
        overhang = _number(overhang_ft, "overhang", 0.0, 50.0)
        opening_text = _clean(opening, 20).lower()
        if opening_text not in OPENINGS:
            raise ShadeError("opening must be one of: " + ", ".join(OPENINGS))
        summer_day = _parse_date(summer_date)
        winter_day = _parse_date(winter_date)
        # Evaluate at local solar noon, not at clock 12:00.  Solar noon shifts
        # with longitude and the time-zone offset, so clock noon is wrong for
        # most places and can even be night near the day line.
        solar_noon = _hhmm(12.0 - longitude / 15.0 + offset)
        summer_sun = self.sun_position(latitude, longitude, summer_day.isoformat(), solar_noon, utc_offset_hours=offset)
        winter_sun = self.sun_position(latitude, longitude, winter_day.isoformat(), solar_noon, utc_offset_hours=offset)
        summer_shadow = self.shadow(
            latitude,
            longitude,
            summer_day.isoformat(),
            solar_noon,
            object_height_ft=max(overhang, 0.1),
            utc_offset_hours=offset,
        )
        winter_shadow = self.shadow(
            latitude,
            longitude,
            winter_day.isoformat(),
            solar_noon,
            object_height_ft=max(overhang, 0.1),
            utc_offset_hours=offset,
        )
        tips = [
            "Shade west and south openings in summer with an awning, tarp, vine trellis or light-colored cover that you can remove in winter.",
            "Open opposite windows or vents for cross-ventilation when outdoor air is cooler and it is safe to open them.",
            "Close windows and shades during a hot day, then ventilate at night when it cools and it is safe.",
            "Use light-colored or reflective cover on sun-facing surfaces; keep the sleeping area shaded and ventilated.",
            "Do not use a gas stove, oven, charcoal grill or generator indoors for heat or cooling.",
            "Check local weather alerts and move to a cooler or warmer safe place when the shelter is too hot or too cold.",
        ]
        if opening_text in ("west", "east"):
            tips.insert(0, "This opening faces the low morning or afternoon sun. A movable shade is more useful than a fixed deep overhang.")
        if opening_text == "south":
            tips.insert(0, "At northern latitudes a south opening gets strong high summer sun and helpful low winter sun. Use a movable summer shade.")
        if overhang <= 0.0:
            tips.insert(1, "No overhang is planned. Add a removable shade or a tree for summer sun.")
        record = {
            "id": uuid.uuid4().hex[:10],
            "name": clean_name,
            "lat": round(latitude, 5),
            "lon": round(longitude, 5),
            "opening": opening_text,
            "overhang_ft": round(overhang, 2),
            "solar_noon_local": solar_noon,
            "summer": {
                "date": summer_day.isoformat(),
                "noon_elevation_deg": summer_sun["elevation_deg"],
                "noon_azimuth_deg": summer_sun["azimuth_deg"],
                "noon_shadow_ft": summer_shadow["shadow_length_ft"],
                "note": "Higher summer sun gives more shade from the same overhead cover.",
            },
            "winter": {
                "date": winter_day.isoformat(),
                "noon_elevation_deg": winter_sun["elevation_deg"],
                "noon_azimuth_deg": winter_sun["azimuth_deg"],
                "noon_shadow_ft": winter_shadow["shadow_length_ft"],
                "note": "Low winter sun can enter south openings; keep a removable shade for summer only.",
            },
            "cooling_tips": tips,
            "warnings": [],
            "safety": _safety(),
            "note": _clean(note),
            "created_at": self._now(),
            "limits": LIMITS,
        }
        state = _load_state(self.root)
        state["designs"].append(record)
        _save_state(self.root, state)
        self._log(
            "action",
            "Shade design saved",
            f"{clean_name} at {round(latitude, 3)}, {round(longitude, 3)}",
            design_id=record["id"],
        )
        return dict(record)

    def list_designs(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in _load_state(self.root).get("designs") or []]

    def show_design(self, ident: Any) -> Dict[str, Any]:
        key = _clean(ident, 80)
        for row in self.list_designs():
            if row.get("id") == key or str(row.get("name") or "").casefold() == key.casefold():
                return row
        raise ShadeError(f"No shade design with id or name {key!r}")

    def safety(self) -> Dict[str, Any]:
        return _safety()

    def sources(self) -> List[Dict[str, str]]:
        return source_records(
            ["nws-heat", "nws-heat-risk", "nws-cold", "ready-shelter", "ready-plan"]
        )

    def status(self) -> Dict[str, Any]:
        rows = self.list_designs()
        return {
            "design_count": len(rows),
            "designs": [
                {
                    "id": row.get("id"),
                    "name": row.get("name"),
                    "opening": row.get("opening"),
                    "lat": row.get("lat"),
                    "lon": row.get("lon"),
                }
                for row in rows[-25:]
            ],
            "limits": LIMITS,
            "safety": self.safety(),
        }


def format_sun(data: Mapping[str, Any]) -> str:
    lines = [
        f"Sun at {data.get('lat')}, {data.get('lon')} on {data.get('date')} {data.get('time')} (UTC offset {data.get('utc_offset_hours')})",
        f"  Elevation: {data.get('elevation_deg')} degrees",
        f"  Azimuth: {data.get('azimuth_deg')} degrees from north",
        f"  Daytime: {'yes' if data.get('is_day') else 'no'}",
        f"  Approximate solar noon: {data.get('solar_noon_local')}",
        "  " + str(data.get("note") or ""),
    ]
    return "\n".join(lines)


def format_shadow(data: Mapping[str, Any]) -> str:
    direction = data.get("shadow_direction_deg")
    direction_text = "none" if direction is None else f"{direction} degrees from north"
    return "\n".join(
        [
            f"Shadow length: {data.get('shadow_length_ft')} ft",
            f"  Shadow points: {direction_text}",
            f"  Sun elevation: {data.get('elevation_deg')} degrees",
            "  " + str(data.get("note") or ""),
        ]
    )


def format_design(record: Mapping[str, Any]) -> str:
    summer = record.get("summer") or {}
    winter = record.get("winter") or {}
    lines = [
        f"Shade design {record.get('id')}: {record.get('name')}",
        f"  Location: {record.get('lat')}, {record.get('lon')}; opening: {record.get('opening')}; overhang: {record.get('overhang_ft')} ft",
        f"  Summer noon sun: {summer.get('noon_elevation_deg')} deg, shadow {summer.get('noon_shadow_ft')} ft",
        f"  Winter noon sun: {winter.get('noon_elevation_deg')} deg, shadow {winter.get('noon_shadow_ft')} ft",
        "  Cooling tips:",
    ]
    for tip in record.get("cooling_tips") or []:
        lines.append(f"  - {tip}")
    safety = record.get("safety") or {}
    if safety:
        lines.append("  Stop and get help: " + str(safety.get("stop_and_get_help") or ""))
    if record.get("note"):
        lines.append("  Note: " + str(record["note"]))
    lines.append("  " + str(record.get("limits") or LIMITS))
    return "\n".join(lines)


def format_status(data: Mapping[str, Any]) -> str:
    lines = [f"Shade designs saved: {data.get('design_count', 0)}"]
    for row in data.get("designs") or []:
        lines.append(
            f"  - {row.get('name')} [{row.get('id')}] opening {row.get('opening')} at {row.get('lat')}, {row.get('lon')}"
        )
    lines.append("  " + str(data.get("limits") or LIMITS))
    return "\n".join(lines)


def add_arguments(parser: Any) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=["sun", "shadow", "design", "list", "show", "status", "safety", "sources"],
        help="sun, shadow, design, list, show, status, safety or sources (default status)",
    )
    parser.add_argument("value", nargs="?", default="", help="design name for design, or id/name for show")
    parser.add_argument("--name", default="", help="design name")
    parser.add_argument("--lat", type=float, default=None, help="latitude in degrees, -90 to 90")
    parser.add_argument("--lon", type=float, default=None, help="longitude in degrees, -180 to 180")
    parser.add_argument("--date", default="", help="date YYYY-MM-DD (default today)")
    parser.add_argument(
        "--time",
        default="12:00",
        help="local clock time HH:MM (default 12:00). With --utc-offset 0 (the default), this is UTC; add your zone offset for other places",
    )
    parser.add_argument("--utc-offset", dest="utc_offset", type=float, default=0.0, help="UTC offset in hours, e.g. -7 for Mountain Standard Time (default 0)")
    parser.add_argument("--height-ft", dest="height_ft", type=float, default=8.0, help="object height in feet for shadow (default 8)")
    parser.add_argument("--opening", default="south", help="main opening direction for design (default south)")
    parser.add_argument("--overhang-ft", dest="overhang_ft", type=float, default=2.0, help="overhang in feet for design (default 2)")
    parser.add_argument("--summer-date", dest="summer_date", default="2026-06-21", help="summer date (default 2026-06-21)")
    parser.add_argument("--winter-date", dest="winter_date", default="2026-12-21", help="winter date (default 2026-12-21)")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: Any) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    designer = ShadeDesigner(workspace)
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    date_value = str(getattr(args, "date", "") or "").strip() or _date.today().isoformat()
    try:
        if action == "sun":
            if args.lat is None or args.lon is None:
                print("Add --lat and --lon.")
                return 2
            data = designer.sun_position(
                args.lat, args.lon, date_value, args.time, utc_offset_hours=args.utc_offset
            )
            _print_json(data) if as_json else print(format_sun(data))
            return 0
        if action == "shadow":
            if args.lat is None or args.lon is None:
                print("Add --lat and --lon.")
                return 2
            data = designer.shadow(
                args.lat,
                args.lon,
                date_value,
                args.time,
                object_height_ft=args.height_ft,
                utc_offset_hours=args.utc_offset,
            )
            _print_json(data) if as_json else print(format_shadow(data))
            return 0
        if action == "design":
            if args.lat is None or args.lon is None:
                print("Add --lat and --lon.")
                return 2
            name = str(getattr(args, "name", "") or "").strip() or value
            if not name:
                print("Give the design a name with --name or a value.")
                return 2
            record = designer.design(
                name,
                lat=args.lat,
                lon=args.lon,
                opening=args.opening,
                overhang_ft=args.overhang_ft,
                summer_date=args.summer_date,
                winter_date=args.winter_date,
                utc_offset_hours=args.utc_offset,
                note=args.note,
            )
            _print_json(record) if as_json else print(format_design(record))
            return 0
        if action == "list":
            rows = designer.list_designs()
            if as_json:
                _print_json({"designs": rows, "count": len(rows), "limits": LIMITS})
            else:
                print(format_status(designer.status()))
            return 0
        if action == "show":
            if not value and not getattr(args, "name", ""):
                print("Give a design id or name.")
                return 2
            record = designer.show_design(value or args.name)
            _print_json(record) if as_json else print(format_design(record))
            return 0
        if action == "safety":
            block = designer.safety()
            if as_json:
                _print_json(block)
            else:
                print(block["why"])
                print("Recognize: " + block["recognize"])
                print("Safe procedure: " + block["safe_procedure"])
                print("Stop and get help: " + block["stop_and_get_help"])
                for source in block["sources"]:
                    print(f"- {source['publisher']}, {source['title']}: {source['url']}")
            return 0
        if action == "sources":
            rows = designer.sources()
            if as_json:
                _print_json({"sources": rows})
            else:
                for source in rows:
                    print(f"- {source['publisher']}, {source['title']}: {source['url']}")
            return 0
        data = designer.status()
        _print_json(data) if as_json else print(format_status(data))
        return 0
    except (ShadeError, OSError, ValueError) as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2, sort_keys=True))
        else:
            print(f"Shade designer could not finish: {exc}")
        return 2
