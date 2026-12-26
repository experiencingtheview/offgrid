"""Convoy camp planner: shared supplies, layout, quiet hours and perimeter.

This is a local planning helper for a group camp or convoy stop.  It keeps the
camp plan in ``.offgrid/field/camp.json`` and prints one plain summary:

* shared water, power and fuel totals with the spare capacity left over;
* generator placement warnings (outdoors, more than 20 ft from doors, windows
  and vents, per CDC and CPSC guidance);
* quiet hours selected by the group;
* perimeter notes, with a stronger warning for a dry wash, arroyo or other
  flood-prone spot.

Limits, stated plainly:

* This is a planning tool only.  Supplies and daily use rates are estimates
  the owner enters.
* Water need uses the Ready.gov planning estimate of one US gallon per person
  per day only when the owner gives people and days and no other use rate.
* OffGrid does not know local camp rules, fire bans or weather warnings.
  Always check official National Weather Service warnings and local rules.
* No real hardware, radio or sensor was tested here.

Every safety explanation says what the hazard is, how to recognize it, what
to do safely, when to stop and get help, and which official source supports
it.

Sources live in :mod:`offgrid.field_sources`.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import OFFICIAL_HOSTS, source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "camp.json"
SCHEMA_VERSION = 1

LITERS_PER_GALLON = 3.785411784
GENERATOR_MIN_DISTANCE_FT = 20.0
ZONES = ("tent", "trailer", "generator", "kitchen", "quiet", "other")
HAZARDS = ("general", "flood", "road", "wildlife")
MAX_TEXT = 500
MAX_NAME = 120

_QUIET_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")

BASE_SOURCE_IDS: Tuple[str, ...] = (
    "ready-water",
    "cdc-water-treatment",
    "cdc-water-storage",
    "cdc-co",
    "cpsc-generator",
    "nws-arroyo",
    "nws-flood",
    "nws-wind",
    "ready-plan",
)

ESTIMATES_NOTE = (
    "Supplies and daily use rates are estimates you entered. Water need uses "
    "the Ready.gov planning estimate of one US gallon (about 3.79 L) per "
    "person per day only when you give people and days and no other use rate. "
    "This plan does not replace official weather warnings or local camp rules."
)


class CampError(ValueError):
    """A camp plan setting or action was not valid."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    if value is None:
        return ""
    text = " ".join(str(value).split())
    return text[:limit]


def _name(value: Any, label: str, *, required: bool = True) -> str:
    text = _clean(value, MAX_NAME)
    if required and not text:
        raise CampError(f"{label} cannot be empty")
    return text


def _slug(value: Any, label: str) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9_.-]+", "-", text).strip("-.")
    if not text or not _SLUG_RE.match(text) or ".." in text:
        raise CampError(
            f"{label} must be a short name using letters, digits, '.', '-' or '_'"
        )
    return text


def _number(
    value: Any,
    label: str,
    minimum: float = 0.0,
    maximum: float = 1_000_000_000.0,
) -> float:
    if isinstance(value, bool):
        raise CampError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise CampError(f"{label} must be a number") from None
    if number != number or number < minimum or number > maximum:
        raise CampError(f"{label} must be between {minimum:g} and {maximum:g}")
    return number


def _whole(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise CampError(f"{label} must be a whole number")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise CampError(f"{label} must be a whole number") from None
    if number < minimum or number > maximum:
        raise CampError(f"{label} must be between {minimum} and {maximum}")
    return number


def _bool_or_none(value: Any, label: str) -> Optional[bool]:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("yes", "true", "on", "1", "outdoors", "outdoor"):
        return True
    if text in ("no", "false", "off", "0", "indoors", "indoor"):
        return False
    raise CampError(f"{label} must be yes or no")


def _round(value: float, places: int = 2) -> float:
    return round(float(value), places)


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_camp() -> Dict[str, Any]:
    return {
        "name": "",
        "created_at": "",
        "updated_at": "",
        "rigs": {},
        "reserve_pct": 0.0,
        "quiet_hours": {"start": "", "end": ""},
        "perimeter": [],
    }


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state: Dict[str, Any] = {"version": SCHEMA_VERSION, "camp": _empty_camp()}
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    camp = raw.get("camp")
    if not isinstance(camp, Mapping):
        return state
    clean = _empty_camp()
    clean["name"] = _clean(camp.get("name"), MAX_NAME)
    clean["created_at"] = _clean(camp.get("created_at"), 40)
    clean["updated_at"] = _clean(camp.get("updated_at"), 40)
    try:
        clean["reserve_pct"] = _number(camp.get("reserve_pct", 0.0), "reserve", 0.0, 100.0)
    except CampError:
        clean["reserve_pct"] = 0.0
    quiet = camp.get("quiet_hours")
    if isinstance(quiet, Mapping):
        clean["quiet_hours"] = {
            "start": _clean(quiet.get("start"), 5),
            "end": _clean(quiet.get("end"), 5),
        }
    rigs = camp.get("rigs")
    if isinstance(rigs, Mapping):
        for key, row in list(rigs.items())[:100]:
            if not isinstance(row, Mapping):
                continue
            ident = _clean(row.get("id") or key, 64)
            if not ident:
                continue
            try:
                spot = row.get("spot") if isinstance(row.get("spot"), Mapping) else {}
                clean["rigs"][ident] = {
                    "id": ident,
                    "name": _clean(row.get("name") or ident, MAX_NAME),
                    "water_l": _number(row.get("water_l", 0.0), "water"),
                    "power_wh": _number(row.get("power_wh", 0.0), "power"),
                    "fuel_l": _number(row.get("fuel_l", 0.0), "fuel"),
                    "people": _whole(row.get("people", 0), "people", 0, 10000),
                    "days": _whole(row.get("days", 1), "days", 1, 3650),
                    "water_use_l_per_day": (
                        None
                        if row.get("water_use_l_per_day") is None
                        else _number(row.get("water_use_l_per_day"), "water use")
                    ),
                    "power_use_per_day": _number(row.get("power_use_per_day", 0.0), "power use"),
                    "fuel_use_per_day": _number(row.get("fuel_use_per_day", 0.0), "fuel use"),
                    "spot": {
                        "zone": _clean(spot.get("zone"), 20),
                        "outdoors": (
                            None
                            if spot.get("outdoors") is None
                            else bool(spot.get("outdoors"))
                        ),
                        "distance_ft": (
                            None
                            if spot.get("distance_ft") is None
                            else _number(spot.get("distance_ft"), "distance")
                        ),
                        "flood_prone": bool(spot.get("flood_prone", False)),
                    },
                }
            except CampError:
                continue
    perimeter = camp.get("perimeter")
    if isinstance(perimeter, list):
        for row in perimeter[:200]:
            if not isinstance(row, Mapping):
                continue
            label = _clean(row.get("label"), MAX_NAME)
            if not label:
                continue
            hazard = _clean(row.get("hazard"), 20) or "general"
            if hazard not in HAZARDS:
                hazard = "general"
            clean["perimeter"].append(
                {
                    "id": _clean(row.get("id"), 32) or uuid.uuid4().hex[:8],
                    "label": label,
                    "hazard": hazard,
                    "note": _clean(row.get("note")),
                    "added_at": _clean(row.get("added_at"), 40),
                }
            )
    state["camp"] = clean
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    base = Path(root).expanduser()
    path = _state_path(base)
    if not safe_state_path(base, path):
        raise CampError("the camp plan path is not safe to write")
    write_private_json(
        base,
        path,
        {"version": SCHEMA_VERSION, "camp": dict(state.get("camp") or {})},
        error_cls=CampError,
        invalid_message="the camp plan path is not safe to write",
        failure_prefix="the camp plan could not be saved",
    )


def _source_http_check(records: Sequence[Mapping[str, Any]]) -> bool:
    """True when every source URL uses an official host and https."""
    for row in records:
        url = str(row.get("url") or "")
        if not url.startswith("https://"):
            return False
        host = url.split("://", 1)[1].split("/", 1)[0].lower()
        if not any(host == allowed or host.endswith("." + allowed) for allowed in OFFICIAL_HOSTS):
            return False
    return True


def _guidance(
    *,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Sequence[str],
) -> Dict[str, Any]:
    return {
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


# ---------------------------------------------------------------------------
# planner
# ---------------------------------------------------------------------------
class CampPlanner:
    """Local camp plan with shared resources, layout, quiet hours and perimeter."""

    def __init__(self, root: Any, *, clock: Optional[Callable[[], float]] = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._state = _load_state(self.root)

    # -- internals --------------------------------------------------------
    @property
    def camp(self) -> Dict[str, Any]:
        return self._state["camp"]

    def _require_camp(self) -> Dict[str, Any]:
        if not self.camp.get("name"):
            raise CampError(
                "No camp is saved yet. Create one first: offgrid camp create \"Camp name\""
            )
        return self.camp

    def _touch(self) -> None:
        self.camp["updated_at"] = utc_stamp(self.clock)

    def _save(self) -> None:
        self._touch()
        _save_state(self.root, self._state)

    def _log(self, level: str, title: str, detail: str, **meta: Any) -> None:
        try:
            payload = {"level": level}
            payload.update(meta)
            log_record(
                self.root,
                "alert" if level in ("warning", "critical") else "decision",
                "camp",
                title,
                detail,
                meta=payload,
            )
        except FieldLogError:
            pass

    def _rig(self, ref: Any) -> Dict[str, Any]:
        camp = self._require_camp()
        text = _clean(ref, MAX_NAME)
        if not text:
            raise CampError("rig name cannot be empty")
        rigs = camp["rigs"]
        try:
            key = _slug(text, "rig")
        except CampError:
            key = ""
        if key and key in rigs:
            return rigs[key]
        folded = text.casefold()
        for row in rigs.values():
            if str(row.get("name") or "").casefold() == folded or row.get("id") == text:
                return row
        raise CampError(f"No rig named {text!r} is in this camp")

    # -- setup ------------------------------------------------------------
    def create(self, name: Any) -> Dict[str, Any]:
        """Create the camp (or rename an empty existing camp)."""
        clean = _name(name, "camp name")
        existing = self.camp.get("name")
        if existing and self.camp.get("rigs"):
            raise CampError(
                "A camp is already saved with rigs. Use the current camp or start a new workspace."
            )
        now = utc_stamp(self.clock)
        if not existing:
            self.camp["created_at"] = now
        self.camp["name"] = clean
        self._save()
        self._log("notice", "Camp plan created", f"Camp {clean!r} was created.")
        return self.status()

    def add_rig(
        self,
        name: Any,
        *,
        water_l: Any = 0.0,
        power_wh: Any = 0.0,
        fuel_l: Any = 0.0,
        people: Any = 0,
        days: Any = 1,
        water_use_l_per_day: Any = None,
        power_use_per_day: Any = 0.0,
        fuel_use_per_day: Any = 0.0,
        notes: Any = "",
    ) -> Dict[str, Any]:
        """Add one rig or group with its supplies and planned daily use."""
        camp = self._require_camp()
        clean_name = _name(name, "rig name")
        ident = _slug(clean_name, "rig")
        if ident in camp["rigs"]:
            raise CampError(f"A rig named {clean_name!r} is already in this camp")
        row = {
            "id": ident,
            "name": clean_name,
            "water_l": _number(water_l, "water"),
            "power_wh": _number(power_wh, "power"),
            "fuel_l": _number(fuel_l, "fuel"),
            "people": _whole(people, "people", 0, 10000),
            "days": _whole(days, "days", 1, 3650),
            "water_use_l_per_day": (
                None
                if water_use_l_per_day is None
                else _number(water_use_l_per_day, "water use per day")
            ),
            "power_use_per_day": _number(power_use_per_day, "power use per day"),
            "fuel_use_per_day": _number(fuel_use_per_day, "fuel use per day"),
            "notes": _clean(notes),
            "spot": {
                "zone": "",
                "outdoors": None,
                "distance_ft": None,
                "flood_prone": False,
            },
        }
        camp["rigs"][ident] = row
        self._save()
        self._log("action", "Rig added", f"Rig {clean_name!r} was added to the camp plan.")
        return dict(row)

    def set_reserve(self, pct: Any) -> Dict[str, Any]:
        """Set the reserve share of each supply (user-set, 0 to 100 percent)."""
        camp = self._require_camp()
        reserve = _number(pct, "reserve percent", 0.0, 100.0)
        camp["reserve_pct"] = reserve
        self._save()
        return {"reserve_pct": reserve}

    def set_spot(
        self,
        rig: Any,
        zone: Any,
        *,
        outdoors: Any = None,
        distance_ft: Any = None,
        flood_prone: Any = False,
    ) -> Dict[str, Any]:
        """Place one rig in a zone and record generator distance and flood risk."""
        row = self._rig(rig)
        clean_zone = _clean(zone, 20).lower()
        if clean_zone not in ZONES:
            raise CampError("zone must be one of: " + ", ".join(ZONES))
        outdoors_value = _bool_or_none(outdoors, "outdoors")
        distance = (
            None
            if distance_ft is None
            else _number(distance_ft, "distance from doors, windows and vents")
        )
        if isinstance(flood_prone, str):
            flood = flood_prone.strip().lower() in ("yes", "true", "on", "1")
        else:
            flood = bool(flood_prone)
        row["spot"] = {
            "zone": clean_zone,
            "outdoors": outdoors_value,
            "distance_ft": distance,
            "flood_prone": flood,
        }
        self._save()
        return dict(row["spot"])

    def set_quiet(self, start: Any, end: Any) -> Dict[str, Any]:
        """Set quiet hours in 24-hour HH:MM form.  Crossing midnight is allowed."""
        camp = self._require_camp()
        start_text = _clean(start, 5)
        end_text = _clean(end, 5)
        for label, value in (("quiet start", start_text), ("quiet end", end_text)):
            if not _QUIET_RE.match(value or ""):
                raise CampError(f"{label} must be a 24-hour time like 22:00")
        if start_text == end_text:
            raise CampError("quiet hours must have different start and end times")
        camp["quiet_hours"] = {"start": start_text, "end": end_text}
        self._save()
        self._log("decision", "Quiet hours set", f"Quiet hours are {start_text} to {end_text}.")
        return {
            "start": start_text,
            "end": end_text,
            "note": "Quiet hours are a group agreement. OffGrid does not enforce them.",
        }

    def add_perimeter(
        self, label: Any, hazard: Any = "general", note: Any = ""
    ) -> Dict[str, Any]:
        """Add a perimeter note (road, water/wash, wildlife or general)."""
        camp = self._require_camp()
        clean_label = _name(label, "perimeter label")
        clean_hazard = _clean(hazard, 20).lower() or "general"
        if clean_hazard not in HAZARDS:
            raise CampError("hazard must be one of: " + ", ".join(HAZARDS))
        entry = {
            "id": uuid.uuid4().hex[:8],
            "label": clean_label,
            "hazard": clean_hazard,
            "note": _clean(note),
            "added_at": utc_stamp(self.clock),
        }
        camp["perimeter"].append(entry)
        self._save()
        return dict(entry)

    # -- planning ---------------------------------------------------------
    def _resource_plan(self, campaign: Mapping[str, Any]) -> Dict[str, Any]:
        reserve_pct = float(campaign.get("reserve_pct") or 0.0)
        water_supply = water_need = 0.0
        power_supply = power_need = 0.0
        fuel_supply = fuel_need = 0.0
        for row in campaign.get("rigs", {}).values():
            days = int(row.get("days") or 1)
            people = int(row.get("people") or 0)
            water_supply += float(row.get("water_l") or 0.0)
            power_supply += float(row.get("power_wh") or 0.0)
            fuel_supply += float(row.get("fuel_l") or 0.0)
            use = row.get("water_use_l_per_day")
            if use is None:
                water_need += people * days * LITERS_PER_GALLON
            else:
                water_need += float(use) * days
            power_need += float(row.get("power_use_per_day") or 0.0) * days
            fuel_need += float(row.get("fuel_use_per_day") or 0.0) * days

        def bucket(supply: float, need: float, unit: str) -> Dict[str, Any]:
            reserve = reserve_pct / 100.0 * supply
            spare = supply - need
            shortfall = max(0.0, need + reserve - supply)
            return {
                "supply": _round(supply),
                "need": _round(need),
                "spare": _round(spare),
                "reserve": _round(reserve),
                "shortfall": _round(shortfall),
                "ok": bool(spare + 1e-9 >= reserve),
                "unit": unit,
            }

        return {
            "water": bucket(water_supply, water_need, "L"),
            "power": bucket(power_supply, power_need, "Wh"),
            "fuel": bucket(fuel_supply, fuel_need, "L"),
            "reserve_pct": reserve_pct,
        }

    def _resource_warnings(self, resources: Mapping[str, Any]) -> List[Dict[str, Any]]:
        warnings: List[Dict[str, Any]] = []
        specs = (
            (
                "water",
                "Water shortfall",
                "water",
                "Water supply is below the planned need plus your reserve.",
                "Add up your containers and compare them with the plan before you leave.",
                "Add water, reduce planned days, or find a refill point. If water quality is uncertain, treat it before drinking: boiling is the best way to kill germs.",
                "If drinking water runs out, or someone shows severe thirst, confusion or fainting, get help and call local emergency services.",
                ("ready-water", "cdc-water-treatment", "cdc-water-storage"),
            ),
            (
                "power",
                "Power shortfall",
                "power_wh",
                "Planned power use is more than the camp's supply and reserve.",
                "Compare your battery or generator capacity with the planned daily use and days.",
                "Add power capacity, reduce planned use, or plan to charge from a safe outdoor source. Never run a fuel generator in an enclosed space.",
                "If power is needed for medical equipment or heating, get help before it runs out and follow your equipment's instructions.",
                ("cdc-co", "cpsc-generator"),
            ),
            (
                "fuel",
                "Fuel shortfall",
                "fuel_l",
                "Planned fuel use is more than the camp's fuel supply and reserve.",
                "Compare fuel containers with planned daily use and days.",
                "Add fuel, reduce planned use, or plan a safe refill. Store fuel away from flames, sparks and sleeping areas, and never refuel a hot engine.",
                "If fuel spills or ignites, move people away and call local emergency services. Do not fight a growing fire.",
                ("cdc-co", "cpsc-generator"),
            ),
        )
        for key, title, _meta, why, recognize, procedure, stop, source_ids in specs:
            bucket = resources[key]
            if bucket["shortfall"] > 0 or not bucket["ok"]:
                warnings.append(
                    {
                        "id": f"resource-{key}",
                        "level": "warning",
                        "title": title,
                        "resource": key,
                        "shortfall": bucket["shortfall"],
                        "why": why,
                        "recognize": recognize,
                        "safe_procedure": procedure,
                        "stop_and_get_help": stop,
                        "sources": source_records(source_ids),
                    }
                )
        return warnings

    def _is_generator_spot(self, spot: Mapping[str, Any]) -> bool:
        zone = str(spot.get("zone") or "")
        if zone == "generator":
            return True
        # A rig placed in the quiet zone with generator-style placement details
        # is treated as a generator so the quiet-zone notice still fires.
        return zone == "quiet" and (
            spot.get("outdoors") is not None or spot.get("distance_ft") is not None
        )

    def _layout_warnings(self, campaign: Mapping[str, Any]) -> List[Dict[str, Any]]:
        warnings: List[Dict[str, Any]] = []
        for row in campaign.get("rigs", {}).values():
            spot = row.get("spot") or {}
            zone = str(spot.get("zone") or "")
            if not zone:
                continue
            rig_name = str(row.get("name") or row.get("id") or "rig")
            if spot.get("flood_prone"):
                warnings.append(
                    {
                        "id": f"flood-{row.get('id')}",
                        "level": "warning",
                        "title": f"{rig_name} is on a flood-prone spot",
                        "rig": rig_name,
                        "why": (
                            "Dry washes, arroyos and low ground can fill with fast-moving water very quickly, even when it is not raining where you stand."
                        ),
                        "recognize": (
                            "Look for a dry creek bed, gully, wash, canyon floor or low ground, and check whether rain is forecast nearby."
                        ),
                        "safe_procedure": (
                            "Move tents, vehicles and gear to higher ground before rain is near. Never camp in a wash or arroyo. Check official National Weather Service flood watches and warnings."
                        ),
                        "stop_and_get_help": (
                            "If water starts rising or someone is in moving water, call local emergency services. Never drive or walk into flood water."
                        ),
                        "sources": source_records(("nws-arroyo", "nws-flood")),
                    }
                )
            if not self._is_generator_spot(spot):
                continue
            source_ids = ("cdc-co", "cpsc-generator")
            if zone == "quiet":
                warnings.append(
                    {
                        "id": f"quiet-generator-{row.get('id')}",
                        "level": "notice",
                        "title": f"{rig_name} is a generator in the quiet zone",
                        "rig": rig_name,
                        "why": (
                            "Generator noise and fumes do not fit a quiet sleeping area, and exhaust can collect near tents."
                        ),
                        "recognize": (
                            "A generator placed among or beside sleeping spots, or inside the quiet zone."
                        ),
                        "safe_procedure": (
                            "Move the generator outdoors, more than 20 ft from tents, doors, windows and vents, and away from the quiet zone. Agree on quiet hours with the group."
                        ),
                        "stop_and_get_help": (
                            "If someone cannot sleep or feels unwell near generator fumes, move them to fresh air and call local emergency services for headache, dizziness, nausea or confusion."
                        ),
                        "sources": source_records(source_ids),
                    }
                )
            outdoors = spot.get("outdoors")
            distance = spot.get("distance_ft")
            if outdoors is not True:
                warnings.append(
                    {
                        "id": f"generator-outdoors-{row.get('id')}",
                        "level": "critical",
                        "title": f"{rig_name} generator is not recorded as outdoors",
                        "rig": rig_name,
                        "why": (
                            "Carbon monoxide is an invisible, odorless gas that can kill. Generators must run outdoors only, never inside a tent, trailer, garage or other enclosed space."
                        ),
                        "recognize": (
                            "A generator inside, under a tarp close to sleeping space, or where exhaust can enter a door, window or vent."
                        ),
                        "safe_procedure": (
                            "Move the generator outdoors, more than 20 ft from tents, doors, windows and vents. Do not run it in an enclosed space even with doors or windows open."
                        ),
                        "stop_and_get_help": (
                            "If anyone has headache, dizziness, nausea, chest pain or confusion, get everyone to fresh air and call local emergency services."
                        ),
                        "sources": source_records(source_ids),
                    }
                )
            if outdoors is True and distance is None:
                warnings.append(
                    {
                        "id": f"generator-distance-{row.get('id')}",
                        "level": "warning",
                        "title": f"{rig_name} generator distance is unknown",
                        "rig": rig_name,
                        "why": (
                            "Generator exhaust can reach sleeping spaces. CDC and CPSC guidance says to run generators outdoors more than 20 ft from doors, windows and vents."
                        ),
                        "recognize": (
                            "No measured distance from the generator to the nearest tent, door, window or vent."
                        ),
                        "safe_procedure": (
                            "Measure at least 20 ft from sleeping spots, doors, windows and vents, and keep the exhaust pointing away from them. Set the distance with --distance-ft."
                        ),
                        "stop_and_get_help": (
                            "If anyone has headache, dizziness, nausea or confusion, get everyone to fresh air and call local emergency services."
                        ),
                        "sources": source_records(source_ids),
                    }
                )
            elif outdoors is not None and distance is not None and distance < GENERATOR_MIN_DISTANCE_FT:
                warnings.append(
                    {
                        "id": f"generator-close-{row.get('id')}",
                        "level": "critical",
                        "title": f"{rig_name} generator is closer than 20 ft",
                        "rig": rig_name,
                        "why": (
                            "Carbon monoxide from a generator can build up near tents and openings. CDC and CPSC guidance says to keep generators outdoors more than 20 ft from doors, windows and vents."
                        ),
                        "recognize": (
                            "The measured distance from the generator to a tent, door, window or vent is less than 20 ft."
                        ),
                        "safe_procedure": (
                            "Move the generator farther away until it is more than 20 ft from every tent, door, window and vent, with the exhaust pointing away."
                        ),
                        "stop_and_get_help": (
                            "If anyone has headache, dizziness, nausea or confusion, get everyone to fresh air and call local emergency services."
                        ),
                        "sources": source_records(source_ids),
                    }
                )
        return warnings

    def _perimeter_guidance(self, entry: Mapping[str, Any]) -> Dict[str, Any]:
        hazard = str(entry.get("hazard") or "general")
        label = str(entry.get("label") or "perimeter note")
        note = str(entry.get("note") or "")
        suffix = f" ({note})" if note else ""
        if hazard == "flood":
            return _guidance(
                why=(
                    "A wash, arroyo or low spot on the perimeter can flood quickly with fast-moving water, even after rain far away."
                ),
                recognize=(
                    f"Perimeter note: {label}{suffix}. Look for a dry creek bed, gully, low ground or debris lines."
                ),
                safe_procedure=(
                    "Keep tents and vehicles out of the wash and low ground. Move to higher ground before rain is near and check official National Weather Service flood watches and warnings."
                ),
                stop_and_get_help=(
                    "If water starts rising or someone is in moving water, call local emergency services. Never drive or walk into flood water."
                ),
                source_ids=("nws-arroyo", "nws-flood"),
            )
        if hazard == "road":
            return _guidance(
                why=(
                    "A road or track beside camp puts people and animals near moving vehicles, especially in the dark."
                ),
                recognize=f"Perimeter note: {label}{suffix}.",
                safe_procedure=(
                    "Mark the road edge, keep tents and gear back from traffic, use a light at night, and keep children and animals inside the marked camp area."
                ),
                stop_and_get_help=(
                    "If someone is hurt near a road, move to a safe place only if you can do so without traffic and call local emergency services."
                ),
                source_ids=("ready-plan",),
            )
        if hazard == "wildlife":
            return _guidance(
                why=(
                    "Wild animals can be drawn to food, water or garbage, and a frightened animal may bite or charge."
                ),
                recognize=f"Perimeter note: {label}{suffix}.",
                safe_procedure=(
                    "Store food and garbage in closed containers away from sleeping areas, do not feed or approach wildlife, and keep pets leashed or inside."
                ),
                stop_and_get_help=(
                    "If an animal acts aggressive or someone is bitten, move away, call local animal control or wildlife officials, and call local emergency services for a serious injury."
                ),
                source_ids=("ready-plan",),
            )
        return _guidance(
            why=f"Perimeter note: {label}{suffix}. Marking hazards helps the group avoid them in the dark.",
            recognize="Walk the camp edge in daylight and note the hazard, landmarks and the route back to camp.",
            safe_procedure=(
                "Mark the point clearly, tell everyone at camp, and keep emergency contacts and meeting places in the group plan."
            ),
            stop_and_get_help=(
                "If someone is hurt or lost, get them to a safe place and call local emergency services. Follow dispatcher instructions."
            ),
            source_ids=("ready-plan",),
        )

    def plan(self) -> Dict[str, Any]:
        """Build the full local camp plan with resources, warnings and sources."""
        camp = self._require_camp()
        resources = self._resource_plan(camp)
        warnings = self._resource_warnings(resources) + self._layout_warnings(camp)
        quiet = camp.get("quiet_hours") or {}
        if quiet.get("start") and quiet.get("end"):
            quiet_hours = {
                "start": quiet["start"],
                "end": quiet["end"],
                "set": True,
                "note": "Quiet hours are a group agreement. OffGrid does not enforce them.",
            }
        else:
            quiet_hours = {
                "start": "",
                "end": "",
                "set": False,
                "note": "No quiet hours set. Add them with: offgrid camp quiet --start 22:00 --end 06:00",
            }
        perimeter: List[Dict[str, Any]] = []
        for entry in camp.get("perimeter", []):
            row = dict(entry)
            guidance = self._perimeter_guidance(entry)
            row.update(guidance)
            row["level"] = "warning" if entry.get("hazard") == "flood" else "notice"
            perimeter.append(row)
        for warning in warnings:
            if warning["level"] in ("warning", "critical"):
                self._log(warning["level"], warning["title"], warning["why"], id=warning["id"])
        return {
            "camp": {
                "name": camp["name"],
                "created_at": camp["created_at"],
                "updated_at": camp["updated_at"],
                "rig_count": len(camp.get("rigs", {})),
            },
            "resources": resources,
            "layout_warnings": warnings,
            "quiet_hours": quiet_hours,
            "perimeter": perimeter,
            "estimates_note": ESTIMATES_NOTE,
            "sources": source_records(BASE_SOURCE_IDS),
        }

    def status(self) -> Dict[str, Any]:
        """Return a small status summary without running the full plan."""
        camp = self.camp
        if not camp.get("name"):
            return {
                "exists": False,
                "message": "No camp is saved yet. Create one with: offgrid camp create \"Camp name\"",
            }
        return {
            "exists": True,
            "name": camp["name"],
            "rig_count": len(camp.get("rigs", {})),
            "reserve_pct": camp.get("reserve_pct", 0.0),
            "quiet_hours": {
                "start": (camp.get("quiet_hours") or {}).get("start", ""),
                "end": (camp.get("quiet_hours") or {}).get("end", ""),
            },
            "perimeter_count": len(camp.get("perimeter", [])),
            "created_at": camp.get("created_at", ""),
            "updated_at": camp.get("updated_at", ""),
        }

    def sources(self) -> List[Dict[str, Any]]:
        """Return every official source used by the camp planner."""
        return source_records(BASE_SOURCE_IDS)


# ---------------------------------------------------------------------------
# plain text output
# ---------------------------------------------------------------------------
def _format_source_line(sources: Sequence[Mapping[str, Any]]) -> str:
    if not sources:
        return "  Source: none listed"
    first = sources[0]
    return f"  Source: {first.get('publisher')}, {first.get('title')} ({first.get('url')})"


def format_plan(plan: Mapping[str, Any]) -> str:
    """Format one camp plan in plain words."""
    camp = plan.get("camp") or {}
    resources = plan.get("resources") or {}
    lines: List[str] = []
    lines.append(f"Camp: {camp.get('name', '')} ({camp.get('rig_count', 0)} rigs)")
    lines.append("")
    lines.append("Shared supplies:")
    for key, label in (("water", "Water"), ("power", "Power"), ("fuel", "Fuel")):
        bucket = resources.get(key) or {}
        unit = bucket.get("unit", "")
        state = "OK" if bucket.get("ok") else "SHORT"
        lines.append(
            f"  {label}: supply {bucket.get('supply', 0)} {unit}, need {bucket.get('need', 0)} {unit}, "
            f"spare {bucket.get('spare', 0)} {unit}, reserve {bucket.get('reserve', 0)} {unit}, "
            f"shortfall {bucket.get('shortfall', 0)} {unit} [{state}]"
        )
    lines.append(
        f"Reserve is {resources.get('reserve_pct', 0)}% of each supply (set by the owner; default 0)."
    )
    warnings = plan.get("layout_warnings") or []
    lines.append("")
    if not warnings:
        lines.append("Warnings: none from the current plan.")
    else:
        lines.append(f"Warnings ({len(warnings)}):")
        for warning in warnings:
            lines.append(f"- [{warning.get('level', 'notice').upper()}] {warning.get('title', '')}")
            lines.append(f"  Why: {warning.get('why', '')}")
            lines.append(f"  Recognize: {warning.get('recognize', '')}")
            lines.append(f"  Safe setup: {warning.get('safe_procedure', '')}")
            lines.append(f"  Get help: {warning.get('stop_and_get_help', '')}")
            lines.append(_format_source_line(warning.get("sources") or []))
    quiet = plan.get("quiet_hours") or {}
    lines.append("")
    if quiet.get("set"):
        lines.append(f"Quiet hours: {quiet.get('start')} to {quiet.get('end')}. {quiet.get('note', '')}")
    else:
        lines.append(f"Quiet hours: not set. {quiet.get('note', '')}")
    perimeter = plan.get("perimeter") or []
    if perimeter:
        lines.append("")
        lines.append("Perimeter:")
        for entry in perimeter:
            lines.append(f"- [{entry.get('hazard', 'general')}] {entry.get('label', '')}: {entry.get('note', '')}")
            lines.append(f"  Why: {entry.get('why', '')}")
            lines.append(f"  Recognize: {entry.get('recognize', '')}")
            lines.append(f"  Safe setup: {entry.get('safe_procedure', '')}")
            lines.append(f"  Get help: {entry.get('stop_and_get_help', '')}")
            lines.append(_format_source_line(entry.get("sources") or []))
    lines.append("")
    lines.append(plan.get("estimates_note", ""))
    sources = plan.get("sources") or []
    if sources:
        lines.append("")
        lines.append("Sources:")
        for row in sources:
            lines.append(f"- {row.get('publisher')}, {row.get('title')} ({row.get('url')})")
    return "\n".join(lines)


def format_status(status: Mapping[str, Any]) -> str:
    """Format one short status summary."""
    if not status.get("exists"):
        return str(status.get("message") or "No camp is saved yet.")
    quiet = status.get("quiet_hours") or {}
    quiet_text = (
        f"{quiet.get('start')} to {quiet.get('end')}"
        if quiet.get("start") and quiet.get("end")
        else "not set"
    )
    return (
        f"Camp: {status.get('name')}\n"
        f"Rigs: {status.get('rig_count', 0)}\n"
        f"Reserve: {status.get('reserve_pct', 0)}%\n"
        f"Quiet hours: {quiet_text}\n"
        f"Perimeter notes: {status.get('perimeter_count', 0)}"
    )


# ---------------------------------------------------------------------------
# CLI hooks
# ---------------------------------------------------------------------------
def add_arguments(parser: Any) -> None:
    """Register the ``offgrid camp`` arguments on *parser*."""
    parser.add_argument(
        "action",
        nargs="?",
        default="plan",
        choices=[
            "create",
            "add-rig",
            "set-spot",
            "reserve",
            "quiet",
            "perimeter-add",
            "status",
            "plan",
            "sources",
        ],
        help="create, add-rig, set-spot, reserve, quiet, perimeter-add, status, plan or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="camp name for create, or rig name")
    parser.add_argument("--name", default="", help="camp name or rig name")
    parser.add_argument("--water-l", dest="water_l", type=float, default=None, help="water supply in liters")
    parser.add_argument("--power-wh", dest="power_wh", type=float, default=None, help="power supply in watt-hours")
    parser.add_argument("--fuel-l", dest="fuel_l", type=float, default=None, help="fuel supply in liters")
    parser.add_argument("--people", type=int, default=0, help="people in this rig or group")
    parser.add_argument("--days", type=int, default=1, help="number of days in the plan")
    parser.add_argument(
        "--water-use-l-per-day",
        dest="water_use_l_per_day",
        type=float,
        default=None,
        help="planned water use per day; if omitted, uses people and days with the Ready.gov planning estimate",
    )
    parser.add_argument(
        "--power-use-per-day",
        dest="power_use_per_day",
        type=float,
        default=None,
        help="planned power use per day in watt-hours",
    )
    parser.add_argument(
        "--fuel-use-per-day",
        dest="fuel_use_per_day",
        type=float,
        default=None,
        help="planned fuel use per day in liters",
    )
    parser.add_argument(
        "--reserve-pct",
        dest="reserve_pct",
        type=float,
        default=None,
        help="reserve share of each supply, 0 to 100 percent (default 0)",
    )
    parser.add_argument("--zone", default="", help="tent, trailer, generator, kitchen, quiet or other")
    parser.add_argument("--outdoors", default=None, help="generator placement: yes or no")
    parser.add_argument(
        "--distance-ft",
        dest="distance_ft",
        type=float,
        default=None,
        help="distance from the generator to sleeping spots, doors, windows and vents in feet",
    )
    parser.add_argument(
        "--flood-prone",
        dest="flood_prone",
        action="store_true",
        help="mark this spot as flood-prone (wash, arroyo or low ground)",
    )
    parser.add_argument("--start", default="", help="quiet hours start in 24-hour HH:MM")
    parser.add_argument("--end", default="", help="quiet hours end in 24-hour HH:MM")
    parser.add_argument(
        "--hazard",
        default="general",
        help="perimeter hazard: general, flood, road or wildlife",
    )
    parser.add_argument("--label", default="", help="perimeter label")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    import json

    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def handle_cli(args: Any) -> int:
    """Run one ``offgrid camp`` command and return an exit code."""
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    planner = CampPlanner(workspace)
    action = getattr(args, "action", "plan") or "plan"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    name = str(getattr(args, "name", "") or "").strip() or value
    try:
        if action == "sources":
            rows = planner.sources()
            if as_json:
                _print_json(rows)
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
                    print(f"  Supports: {row['supports']}")
            return 0
        if action == "create":
            status = planner.create(name)
            if as_json:
                _print_json(status)
            else:
                print(format_status(status))
            return 0
        if action == "add-rig":
            rig = planner.add_rig(
                name,
                water_l=args.water_l if args.water_l is not None else 0.0,
                power_wh=args.power_wh if args.power_wh is not None else 0.0,
                fuel_l=args.fuel_l if args.fuel_l is not None else 0.0,
                people=args.people,
                days=args.days,
                water_use_l_per_day=args.water_use_l_per_day,
                power_use_per_day=(
                    args.power_use_per_day if args.power_use_per_day is not None else 0.0
                ),
                fuel_use_per_day=(
                    args.fuel_use_per_day if args.fuel_use_per_day is not None else 0.0
                ),
                notes=args.note,
            )
            if as_json:
                _print_json(rig)
            else:
                print(
                    f"Added rig {rig['name']}: water {rig['water_l']} L, power {rig['power_wh']} Wh, "
                    f"fuel {rig['fuel_l']} L, {rig['people']} people for {rig['days']} days."
                )
            return 0
        if action == "set-spot":
            spot = planner.set_spot(
                name,
                args.zone,
                outdoors=args.outdoors,
                distance_ft=args.distance_ft,
                flood_prone=args.flood_prone,
            )
            if as_json:
                _print_json(spot)
            else:
                outdoors = "unknown" if spot["outdoors"] is None else ("yes" if spot["outdoors"] else "no")
                distance = "unknown" if spot["distance_ft"] is None else f"{spot['distance_ft']:g} ft"
                print(
                    f"Spot saved: zone {spot['zone']}, outdoors {outdoors}, distance {distance}, "
                    f"flood-prone {'yes' if spot['flood_prone'] else 'no'}."
                )
                print("Run: offgrid camp plan")
            return 0
        if action == "reserve":
            pct = args.reserve_pct
            if pct is None and value:
                pct = value
            if pct is None:
                print("Set a reserve percent with --reserve-pct N (0 to 100).")
                return 2
            result = planner.set_reserve(pct)
            if as_json:
                _print_json(result)
            else:
                print(f"Reserve is {result['reserve_pct']:g}% of each supply.")
            return 0
        if action == "quiet":
            quiet = planner.set_quiet(args.start, args.end)
            if as_json:
                _print_json(quiet)
            else:
                print(f"Quiet hours saved: {quiet['start']} to {quiet['end']}. {quiet['note']}")
            return 0
        if action == "perimeter-add":
            label = str(getattr(args, "label", "") or "").strip() or value
            entry = planner.add_perimeter(label, hazard=args.hazard, note=args.note)
            if as_json:
                _print_json(entry)
            else:
                print(f"Perimeter note added: [{entry['hazard']}] {entry['label']}")
            return 0
        if action == "status":
            status = planner.status()
            if as_json:
                _print_json(status)
            else:
                print(format_status(status))
            return 0
        if action == "plan":
            plan = planner.plan()
            if as_json:
                _print_json(plan)
            else:
                print(format_plan(plan))
            resources = plan["resources"]
            warnings = plan["layout_warnings"]
            has_warning = any(row.get("level") in ("warning", "critical") for row in warnings)
            short = any(
                not resources[key]["ok"] for key in ("water", "power", "fuel")
            )
            return 1 if has_warning or short else 0
        print("Use: offgrid camp [create|add-rig|set-spot|reserve|quiet|perimeter-add|status|plan|sources]")
        return 2
    except (CampError, OSError) as exc:
        print(f"Camp planner could not finish: {exc}")
        return 2


__all__ = [
    "BASE_SOURCE_IDS",
    "CampError",
    "CampPlanner",
    "ESTIMATES_NOTE",
    "GENERATOR_MIN_DISTANCE_FT",
    "HAZARDS",
    "LITERS_PER_GALLON",
    "SCHEMA_VERSION",
    "ZONES",
    "add_arguments",
    "format_plan",
    "format_status",
    "handle_cli",
]
