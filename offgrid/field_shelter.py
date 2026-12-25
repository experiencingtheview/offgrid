"""Emergency Shelter Builder: local plan and safety checks for scavenged shelter.

OffGrid helps a person plan temporary weather protection from scavenged
materials and record an owner safety checklist.  It does not inspect a site,
calculate load ratings or certify structural safety.

Limits, stated plainly:

* A scavenged lean-to, tarp or scrap shelter is temporary weather protection
  only.  It is never a tornado, hurricane or earthquake safe room.
* For high wind or a tornado warning, go to a small, interior, windowless room
  or basement on the lowest level of a sturdy building, or a FEMA safe room or
  ICC 500 storm shelter.
* Never tie a shelter to power lines, poles, gas meters or unsafe chimneys.
* Never use a gas stove, oven, charcoal grill or generator indoors for heat.
  Generators belong outdoors, at least 20 feet from doors, windows and attached
  garages, and never plugged into house wiring.
* Keep away from flood water.  Move to higher ground when flooding threatens.
* No real structural hardware or sensor was tested here.  Every check uses
  local notes and owner entries only.
"""

from __future__ import annotations

import argparse
import json
import math
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "shelter.json"
SCHEMA_VERSION = 1
MAX_SHELTERS = 100
MAX_MATERIALS = 80
MAX_CHECKS = 20
MAX_TEXT = 500
MAX_NAME = 120

EXPOSURES = ("rain", "wind", "cold", "heat", "flood", "sun")
KINDS = (
    "tarp",
    "rope",
    "pallet",
    "plywood",
    "sheet_metal",
    "branches",
    "blocks",
    "bricks",
    "other",
)

LIMITS = (
    "OffGrid cannot certify structural safety or calculate load ratings for "
    "scavenged materials. A scavenged lean-to, tarp or scrap shelter is "
    "temporary weather protection only and is never a tornado, hurricane or "
    "earthquake safe room. For high wind or a tornado warning, go to a small "
    "interior windowless room or basement on the lowest level of a sturdy "
    "building, or a FEMA safe room or ICC 500 storm shelter. Never tie a "
    "shelter to power lines, poles, gas meters or unsafe chimneys. Never use "
    "a gas stove, oven, charcoal grill or generator indoors for heat. Use a "
    "generator only outdoors, at least 20 feet from doors, windows and "
    "attached garages, and never plug it into house wiring. Keep away from "
    "flood water and move to higher ground when flooding threatens."
)

VERIFICATION_NOTE = (
    "Owner-recorded safety checks only. OffGrid did not inspect the site and "
    "cannot certify structural safety. This is temporary weather protection, "
    "not a safe room."
)

CHECKLIST: Tuple[Dict[str, str], ...] = (
    {
        "key": "sturdy_building_route",
        "label": "I know how to reach a sturdy building or safe room if wind or weather gets worse.",
    },
    {
        "key": "away_from_flood",
        "label": "The shelter is on high ground, out of flood paths, and not in a wash, ditch or low spot.",
    },
    {
        "key": "away_from_lines_and_gas",
        "label": "The shelter is away from power lines, poles, gas meters and chimneys.",
    },
    {
        "key": "materials_inspected",
        "label": "I inspected every material for rot, cracks, nails and sharp edges and set aside damaged pieces.",
    },
    {
        "key": "no_open_flame",
        "label": "There is no open flame, gas stove, charcoal grill or fuel-burning heater inside the shelter.",
    },
    {
        "key": "ventilation",
        "label": "The shelter is ventilated and not sealed tight.",
    },
    {
        "key": "emergency_kit",
        "label": "I have water, a light, a radio or phone, and a family communication plan.",
    },
    {
        "key": "weather_watch",
        "label": "I will watch weather warnings and leave early for a sturdy building or higher ground.",
    },
)
CHECK_KEYS = tuple(row["key"] for row in CHECKLIST)

SOURCE_IDS = (
    "ready-shelter",
    "ready-tornadoes",
    "ready-power-outages",
    "redcross-generator-safety",
    "cdc-co",
    "cpsc-generator",
    "nws-cold",
    "nws-heat",
    "nws-flood",
    "nws-wind",
    "ready-water",
    "ready-plan",
)


class ShelterError(ValueError):
    """A plain-language shelter problem the user can fix."""


class ShelterRefused(ShelterError):
    """A shelter action was refused for safety."""


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _name(value: Any, label: str, *, required: bool = True, limit: int = MAX_NAME) -> str:
    text = _clean(value, limit)
    if required and not text:
        raise ShelterError(f"give {label} a short name")
    return text


def _whole(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise ShelterError(f"{label} must be a whole number from {minimum} to {maximum}")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ShelterError(f"{label} must be a whole number from {minimum} to {maximum}") from None
    if number < minimum or number > maximum:
        raise ShelterError(f"{label} must be a whole number from {minimum} to {maximum}")
    return number


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise ShelterError(f"{label} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ShelterError(f"{label} must be a number") from None
    if not math.isfinite(number) or number < minimum or number > maximum:
        raise ShelterError(f"{label} must be between {minimum:g} and {maximum:g}")
    return round(number, 2)


def _state_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "shelters": []}


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    rows = raw.get("shelters") if isinstance(raw.get("shelters"), list) else []
    shelters: List[Dict[str, Any]] = []
    for item in rows[-MAX_SHELTERS:]:
        if not isinstance(item, Mapping):
            continue
        sh = dict(item)
        if not sh.get("id") or not sh.get("name"):
            continue
        sh["materials"] = [
            dict(row) for row in (sh.get("materials") or []) if isinstance(row, Mapping)
        ][-MAX_MATERIALS:]
        sh["checks"] = [
            dict(row) for row in (sh.get("checks") or []) if isinstance(row, Mapping)
        ][-MAX_CHECKS * 2 :]
        sh["log"] = [dict(row) for row in (sh.get("log") or []) if isinstance(row, Mapping)][-80:]
        if sh.get("exposure") not in EXPOSURES:
            sh["exposure"] = "rain"
        sh["verified"] = bool(sh.get("verified"))
        if not sh.get("status"):
            sh["status"] = "planned"
        shelters.append(sh)
    state["shelters"] = shelters
    return state


def _save_state(root: Path, state: Mapping[str, Any]) -> None:
    path = _state_path(root)
    if not safe_state_path(root, path):
        raise ShelterError("the shelter state path is not safe to write")
    write_private_json(
        root,
        path,
        state,
        error_cls=ShelterError,
        invalid_message="the shelter state path is not safe to write",
        failure_prefix="the shelter state could not be saved",
    )


# ---------------------------------------------------------------------------
# safety content
# ---------------------------------------------------------------------------
def _block(
    hazard: str,
    *,
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: Sequence[str],
) -> Dict[str, Any]:
    return {
        "hazard": hazard,
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


def general_safety() -> Dict[str, Any]:
    return _block(
        "Temporary scavenged shelter",
        why=(
            "Scavenged materials have unknown strength, rot, nails, sharp edges "
            "or contamination. OffGrid cannot calculate load ratings or certify "
            "structural safety. A scavenged shelter is temporary weather "
            "protection only. It is not a safe room and never a tornado, "
            "hurricane or earthquake shelter."
        ),
        recognize=(
            "You are depending on scrap wood, pallets, tarps or sheet metal for "
            "protection; weather warnings are active; the shelter sways, cracks, "
            "leaks or has heavy material overhead."
        ),
        safe_procedure=(
            "Keep the shelter low, small, ventilated and out of flood paths and "
            "away from power lines, poles, gas meters and chimneys. Inspect every "
            "material, do not put heavy materials overhead, and keep a clear "
            "route to a sturdy building. Follow local official instructions."
        ),
        stop_and_get_help=(
            "Leave the shelter and go to a sturdy building or call local "
            "emergency services if it moves, cracks, collapses, catches fire or "
            "anyone is hurt."
        ),
        source_ids=("ready-shelter", "ready-plan", "ready-water"),
    )


def wind_warning() -> Dict[str, Any]:
    return _block(
        "High wind or tornado",
        why=(
            "A scavenged shelter is not a safe room and cannot resist tornado or "
            "hurricane winds or flying debris."
        ),
        recognize=(
            "A wind, tornado, hurricane or severe thunderstorm warning; howling "
            "wind; flying debris; the shelter shaking or lifting."
        ),
        safe_procedure=(
            "Go to a small, interior, windowless room or basement on the lowest "
            "level of a sturdy building, or a FEMA safe room or ICC 500 storm "
            "shelter. Stay away from windows, doors and outside walls, and "
            "protect your head and neck. Leave the scavenged shelter before the "
            "storm arrives."
        ),
        stop_and_get_help=(
            "Call local emergency services if someone is hurt or trapped. "
            "Follow local official instructions and do not go outside during "
            "the storm."
        ),
        source_ids=("ready-tornadoes", "ready-shelter"),
    )


def cold_warning() -> Dict[str, Any]:
    return _block(
        "Cold and indoor heating",
        why=(
            "Cold can cause hypothermia and frostbite. Burning fuel for heat in "
            "an enclosed shelter or using a gas stove or oven to stay warm can "
            "cause carbon monoxide poisoning, fire or burns. Generators, camp "
            "stoves and charcoal grills produce carbon monoxide and must stay "
            "outdoors."
        ),
        recognize=(
            "Shivering, confusion, slurred speech, drowsiness or stiff limbs "
            "(hypothermia); headache, dizziness, nausea, weakness or confusion "
            "in a shelter with a fuel heater or generator (carbon monoxide)."
        ),
        safe_procedure=(
            "Use safe primary heat, warm layers and blankets, or go to a warming "
            "center. Never use a gas stove, oven, charcoal grill or fuel-burning "
            "heater inside the shelter. Use a generator only outdoors, at least "
            "20 feet from doors, windows and attached garages, and plug "
            "appliances directly into it; never plug a generator into a wall "
            "outlet or house wiring. Install working carbon monoxide detectors "
            "on every level of a home."
        ),
        stop_and_get_help=(
            "If you feel sick, dizzy or weak, get to fresh air right away and "
            "call local emergency services. Get medical help for severe cold "
            "signs or suspected carbon monoxide poisoning."
        ),
        source_ids=(
            "nws-cold",
            "cdc-co",
            "cpsc-generator",
            "ready-power-outages",
            "redcross-generator-safety",
        ),
    )


def heat_warning() -> Dict[str, Any]:
    return _block(
        "Heat and poor ventilation",
        why=(
            "Heat can cause heat-related illness or make existing health "
            "conditions worse; a small sealed shelter can get dangerously hot."
        ),
        recognize=(
            "Heavy sweating, weakness, dizziness, headache, nausea, cramps, "
            "confusion, hot skin or fainting."
        ),
        safe_procedure=(
            "Use shade, open ventilation that does not block your exit, drink "
            "water, and go to a cooler place or cooling center. Never use a gas "
            "stove or oven. Check on others and do not leave people or pets in "
            "a parked car."
        ),
        stop_and_get_help=(
            "Call local emergency services for confusion, fainting, hot red "
            "skin or a person who does not improve in a cooler place."
        ),
        source_ids=("nws-heat", "ready-shelter"),
    )


def flood_warning() -> Dict[str, Any]:
    return _block(
        "Flood water",
        why=(
            "Flood water can knock a person down, carry away a vehicle and "
            "contaminate water and supplies. A shelter in a flood path or low "
            "spot can trap you."
        ),
        recognize=(
            "Heavy rain, a flood warning, rising water, water running across "
            "roads or into low ground, and a shelter in a wash, ditch or low "
            "spot."
        ),
        safe_procedure=(
            "Find safe shelter on higher ground or a higher floor. Do not walk, "
            "swim or drive through flood water, and stay off bridges over "
            "fast-moving water. Evacuate if told to do so."
        ),
        stop_and_get_help=(
            "Call local emergency services if you are trapped or someone is in "
            "the water. Follow local evacuation instructions."
        ),
        source_ids=("nws-flood", "ready-shelter"),
    )


MATERIAL_HAZARDS: Dict[str, Dict[str, Any]] = {
    "sheet_metal": {
        "hazard": "Sharp sheet metal edges",
        "why": "Sheet metal can cut hands and arms, and loose panels can fall or blow in wind.",
        "recognize": "Bent or rusty edges, loose panels, unsecured sheets overhead.",
        "safe_procedure": (
            "Wear gloves and eye protection when handling. Keep panels low and "
            "secured, and never place unsecured sheet metal overhead."
        ),
        "stop_and_get_help": (
            "Move away from falling panels and call local emergency services for "
            "a serious cut or crush injury."
        ),
        "source_ids": ("ready-shelter",),
    },
    "blocks": {
        "hazard": "Heavy blocks and bricks",
        "why": "Blocks and bricks are heavy and can crush hands or feet, and stacked blocks can topple.",
        "recognize": "Loose stacks, blocks above sleeping or sitting areas, cracked or unstable blocks.",
        "safe_procedure": (
            "Keep heavy blocks on the ground, never stacked overhead or beside "
            "the sleeping area. Lift with help, keep feet clear and use stable, "
            "sound pieces."
        ),
        "stop_and_get_help": (
            "Call local emergency services if someone is pinned or has a crush injury."
        ),
        "source_ids": ("ready-shelter",),
    },
    "bricks": {
        "hazard": "Heavy bricks",
        "why": "Bricks are heavy and can crush hands or feet, and a leaning stack can fall.",
        "recognize": "Loose stacks, bricks above sleeping or sitting areas, cracked pieces.",
        "safe_procedure": (
            "Keep bricks on the ground, never overhead or beside the sleeping "
            "area. Lift with help and keep feet clear."
        ),
        "stop_and_get_help": (
            "Call local emergency services if someone is pinned or has a crush injury."
        ),
        "source_ids": ("ready-shelter",),
    },
    "plywood": {
        "hazard": "Plywood splinters and nails",
        "why": "Scrap plywood can have splinters, protruding nails and treated or painted wood.",
        "recognize": "Rough edges, loose nails, green or painted boards, rot or delamination.",
        "safe_procedure": (
            "Wear gloves, remove or flatten protruding nails, and set aside rotted "
            "or delaminated sheets. Use sound sheets low to the ground. Do not "
            "burn treated or painted wood."
        ),
        "stop_and_get_help": (
            "Get fresh air and call local emergency services if fire or heavy "
            "smoke starts or someone is hurt by a falling sheet."
        ),
        "source_ids": ("ready-shelter",),
    },
    "pallet": {
        "hazard": "Pallet nails and splinters",
        "why": "Pallets can have protruding nails, splinters, weak boards or chemical stains.",
        "recognize": "Loose slats, rusty nails, stains, strong odor, rot or insect damage.",
        "safe_procedure": (
            "Wear gloves, set aside stained, rotted or insect-damaged pallets, "
            "and never use a questionable pallet overhead or as a sleeping surface."
        ),
        "stop_and_get_help": (
            "Get fresh air and call local emergency services if a pallet fire "
            "starts or someone is hurt by a collapse."
        ),
        "source_ids": ("ready-shelter",),
    },
    "branches": {
        "hazard": "Branches and dead wood",
        "why": "Branches can break, snap under load or fall from above.",
        "recognize": "Cracked, rotten or hanging limbs, dead trees nearby, unstable supports.",
        "safe_procedure": (
            "Use sound low branches only, keep heavy wood off the shelter and "
            "stay clear of dead trees and hanging limbs."
        ),
        "stop_and_get_help": (
            "Move away from cracking branches and call local emergency services "
            "if someone is struck or pinned."
        ),
        "source_ids": ("ready-shelter",),
    },
    "tarp": {
        "hazard": "Tarp wind uplift and traps",
        "why": "A tarp can lift in wind and loose loops or cords can trap a neck or limb.",
        "recognize": "Loose corners flapping, frayed grommets, loops near a child's height.",
        "safe_procedure": (
            "Secure corners low and keep cords short and tied up away from "
            "children. Never use tarp cord for climbing or around the neck."
        ),
        "stop_and_get_help": (
            "Move to a sturdy building if the tarp lifts or tears, and call "
            "local emergency services if someone is trapped or hurt."
        ),
        "source_ids": ("ready-shelter",),
    },
    "rope": {
        "hazard": "Rope loops and climbing risk",
        "why": "Rope can form a strangulation loop or invite climbing on a structure that cannot hold a person.",
        "recognize": "Hanging loops, loose line at child height, rope tied to an unstable frame.",
        "safe_procedure": (
            "Keep rope short, tied up and away from children. Never climb on the "
            "scavenged shelter or use rope to climb."
        ),
        "stop_and_get_help": (
            "Call local emergency services if a person or animal is tangled or hurt."
        ),
        "source_ids": ("ready-shelter",),
    },
    "other": {
        "hazard": "Uninspected scavenged material",
        "why": "Unknown material can hide rot, nails, sharp edges, insects or contamination.",
        "recognize": "Stains, odor, mold, rot, loose nails, sharp edges or insect damage.",
        "safe_procedure": (
            "Inspect before use, wear gloves, set aside questionable pieces and "
            "never use unknown material as an overhead or primary support."
        ),
        "stop_and_get_help": (
            "Get fresh air and call local emergency services if smoke, fire or a "
            "collapse hurts someone or if the shelter moves."
        ),
        "source_ids": ("ready-shelter",),
    },
}


def _material_warning(kind: str) -> Dict[str, Any]:
    row = MATERIAL_HAZARDS.get(kind) or MATERIAL_HAZARDS["other"]
    return _block(
        row["hazard"],
        why=row["why"],
        recognize=row["recognize"],
        safe_procedure=row["safe_procedure"],
        stop_and_get_help=row["stop_and_get_help"],
        source_ids=row["source_ids"],
    )


def _damaged_warning(name: str) -> Dict[str, Any]:
    return _block(
        "Damaged material",
        why=(
            f"The material {name!r} is marked as damaged, cracked, broken or "
            "rotted. It may fail under wind, rain or its own weight."
        ),
        recognize="Rot, cracks, broken pieces, mold, loose fasteners or a note saying it is damaged.",
        safe_procedure=(
            "Set the damaged piece aside. Use only sound material low to the "
            "ground. Never use damaged material overhead or as a main support."
        ),
        stop_and_get_help=(
            "Leave the shelter if any material cracks or moves, and call local "
            "emergency services if someone is hurt."
        ),
        source_ids=("ready-shelter",),
    )


# ---------------------------------------------------------------------------
# shelter builder
# ---------------------------------------------------------------------------
class ShelterBuilder:
    """Local shelter notes and owner safety checks.  Never certifies a structure."""

    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock

    # -- internals --------------------------------------------------------
    def _state(self) -> Dict[str, Any]:
        return _load_state(self.root)

    def _save(self, state: Mapping[str, Any]) -> None:
        _save_state(self.root, state)

    def _log(
        self,
        category: str,
        title: str,
        detail: str = "",
        **meta: Any,
    ) -> None:
        try:
            log_record(self.root, category, "shelter", title, detail, meta=meta, clock=self.clock)
        except FieldLogError:
            pass

    def _find(self, state: Dict[str, Any], shelter_id: Any) -> Dict[str, Any]:
        ident = _clean(shelter_id, 64)
        if not ident:
            raise ShelterError("give a shelter id. Run: offgrid shelter list")
        for row in state["shelters"]:
            if row.get("id") == ident:
                return row
        raise ShelterError(f"No shelter with id {ident!r} is saved")

    def _add_log(self, row: Dict[str, Any], event: str, detail: str) -> None:
        row.setdefault("log", []).append(
            {"at": utc_stamp(self.clock), "event": event, "detail": _clean(detail, 240)}
        )
        row["log"] = row["log"][-80:]

    # -- planning ---------------------------------------------------------
    def _steps_for(self, row: Mapping[str, Any]) -> List[Dict[str, Any]]:
        exposure = str(row.get("exposure") or "rain")
        if exposure == "flood":
            raw = [
                (
                    "Move to higher ground",
                    "Do not shelter in a wash, ditch or low spot. Go to higher ground or a higher floor. Never walk, swim or drive through flood water, and stay off bridges over fast-moving water.",
                ),
            ]
        elif exposure == "wind":
            raw = [
                (
                    "Go to a sturdy building first",
                    "A scavenged shelter is not a safe room. For high wind or a tornado warning, go to a small, interior, windowless room or basement on the lowest level of a sturdy building, or a FEMA safe room or ICC 500 storm shelter.",
                ),
            ]
        else:
            raw = [
                (
                    "Pick a safe site",
                    "Choose high, dry ground away from flood paths, low spots, power lines, poles, dead trees, gas meters and chimneys. Follow local official instructions.",
                ),
            ]
        raw.extend(
            [
                (
                    "Inspect every material",
                    "Check for rot, cracks, nails, sharp edges, insects and contamination. Set aside damaged pieces. Wear gloves and eye protection when handling scrap.",
                ),
                (
                    "Build low, small and ventilated",
                    "Keep the shelter low and small with a clear exit. Never put heavy blocks, bricks or unsecured sheet metal overhead. Never tie the shelter to utility lines, gas meters or chimneys.",
                ),
                (
                    "Keep fire and fuel heat out",
                    "No open flame, gas stove, oven, charcoal grill or fuel-burning heater inside. A generator must stay outdoors, at least 20 feet from doors, windows and attached garages, and never plugged into a wall outlet or house wiring.",
                ),
                (
                    "Stage water, light and a plan",
                    "Keep water, a flashlight or lantern, a radio or phone, and a family communication plan inside. Know where to meet if you separate.",
                ),
                (
                    "Watch the weather and leave early",
                    "Check warnings often. Move to a sturdy building, higher ground or a warming or cooling center before conditions get worse.",
                ),
            ]
        )
        return [
            {"number": index, "title": title, "detail": detail}
            for index, (title, detail) in enumerate(raw, start=1)
        ]

    def _warnings_for(self, row: Mapping[str, Any]) -> List[Dict[str, Any]]:
        exposure = str(row.get("exposure") or "rain")
        warnings: List[Dict[str, Any]] = []
        warnings.append(_block(
            "Scavenged shelter is not a safe room",
            why=(
                "Scavenged materials have unknown strength, rot or damage. OffGrid "
                "cannot calculate load ratings or certify structural safety. It is "
                "not a safe room."
            ),
            recognize=(
                "You are using scrap, tarps or pallets for shelter; wind or "
                "tornado warnings are active; the shelter sways, cracks or leaks."
            ),
            safe_procedure=(
                "Use it only as temporary weather protection. Keep it low, "
                "small, ventilated and away from flood paths, power lines and gas "
                "meters. Keep a clear route to a sturdy building."
            ),
            stop_and_get_help=(
                "Leave for a sturdy building and call local emergency services if "
                "it moves, cracks, collapses, catches fire or anyone is hurt."
            ),
            source_ids=("ready-shelter", "ready-tornadoes"),
        ))
        if exposure == "wind":
            warnings.append(wind_warning())
        elif exposure == "flood":
            warnings.append(flood_warning())
        elif exposure == "cold":
            warnings.append(cold_warning())
        elif exposure == "heat":
            warnings.append(heat_warning())
        elif exposure == "sun":
            warnings.append(heat_warning())
        else:
            warnings.append(general_safety())

        materials = row.get("materials") or []
        if not materials:
            warnings.append(_block(
                "No materials listed",
                why=(
                    "No scavenged materials are recorded yet, so OffGrid cannot "
                    "show material warnings. A sturdy existing building is safer "
                    "than an improvised shelter."
                ),
                recognize="The material list is empty.",
                safe_procedure=(
                    "Use an existing sturdy building if you can. If you must "
                    "build temporary cover, add each sound material and inspect it "
                    "first."
                ),
                stop_and_get_help=(
                    "Go to a sturdy building or call local emergency services if "
                    "you have no safe shelter."
                ),
                source_ids=("ready-shelter", "ready-plan"),
            ))
        seen_kinds: set = set()
        for material in materials:
            kind = str(material.get("kind") or "other")
            if kind not in seen_kinds:
                seen_kinds.add(kind)
                warnings.append(_material_warning(kind))
            condition = str(material.get("condition") or "").lower()
            note = str(material.get("note") or "").lower()
            text = condition + " " + note
            if any(word in text for word in ("rot", "crack", "broken", "damaged", "mold")):
                warnings.append(_damaged_warning(str(material.get("name") or "material")))
        return warnings

    def _refresh_plan(self, row: Dict[str, Any]) -> None:
        row["warnings"] = self._warnings_for(row)
        row["steps"] = self._steps_for(row)
        row["safety"] = self._safety_for_exposure(str(row.get("exposure") or "rain"))
        row["limits"] = LIMITS

    @staticmethod
    def _safety_for_exposure(exposure: str) -> Dict[str, Any]:
        if exposure == "wind":
            base = wind_warning()
        elif exposure == "flood":
            base = flood_warning()
        elif exposure == "cold":
            base = cold_warning()
        elif exposure in ("heat", "sun"):
            base = heat_warning()
        else:
            base = general_safety()
        return dict(base)

    # -- creates and materials -------------------------------------------
    def create(
        self,
        name: Any,
        *,
        exposure: Any = "rain",
        occupants: Any = 1,
        zone: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        shelter_name = _name(name, "the shelter")
        chosen = _clean(exposure, 20).lower()
        if chosen not in EXPOSURES:
            raise ShelterError("exposure must be rain, wind, cold, heat, flood or sun")
        people = _whole(occupants, "occupants", 1, 50)
        state = self._state()
        if len(state["shelters"]) >= MAX_SHELTERS:
            raise ShelterError("the shelter list is full; use a new workspace for another batch")
        now = utc_stamp(self.clock)
        row: Dict[str, Any] = {
            "id": uuid.uuid4().hex[:10],
            "name": shelter_name,
            "exposure": chosen,
            "occupants": people,
            "zone": _clean(zone, MAX_NAME),
            "note": _clean(note, MAX_TEXT),
            "created_at": now,
            "materials": [],
            "checks": [],
            "status": "planned",
            "verified": False,
            "verified_at": "",
            "verification": None,
            "log": [],
        }
        self._add_log(row, "created", f"Created shelter {shelter_name} for {chosen} exposure.")
        self._refresh_plan(row)
        state["shelters"].append(row)
        self._save(state)
        self._log(
            "notice",
            "Emergency shelter plan created",
            f"{shelter_name} ({chosen})",
            shelter_id=row["id"],
        )
        return self.show(row["id"])

    def add_material(
        self,
        shelter_id: Any,
        name: Any,
        *,
        kind: Any = "other",
        quantity: Any = 1,
        condition: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        state = self._state()
        row = self._find(state, shelter_id)
        material_name = _name(name, "the material")
        chosen = _clean(kind, 20).lower() or "other"
        if chosen not in KINDS:
            raise ShelterError("material kind must be: " + ", ".join(KINDS))
        amount = _number(quantity, "quantity", 0.1, 999)
        hazards = [MATERIAL_HAZARDS.get(chosen, MATERIAL_HAZARDS["other"])["hazard"]]
        condition_text = _clean(condition, 160)
        note_text = _clean(note, MAX_TEXT)
        text = (condition_text + " " + note_text).lower()
        if any(word in text for word in ("rot", "crack", "broken", "damaged", "mold")):
            hazards.append("Damaged material needs to be set aside")
        material = {
            "id": uuid.uuid4().hex[:8],
            "name": material_name,
            "kind": chosen,
            "quantity": amount,
            "condition": condition_text,
            "note": note_text,
            "hazards": hazards,
            "added_at": utc_stamp(self.clock),
        }
        row["materials"].append(material)
        row["materials"] = row["materials"][-MAX_MATERIALS:]
        row["verified"] = False
        row["status"] = "planned"
        row["verified_at"] = ""
        row["verification"] = None
        self._add_log(row, "material_added", f"Added {amount:g} x {material_name} ({chosen}).")
        self._refresh_plan(row)
        self._save(state)
        self._log(
            "action",
            "Shelter material added",
            f"{material_name} ({chosen})",
            shelter_id=row["id"],
        )
        return dict(material)

    # -- checks and verification -----------------------------------------
    def plan(self, shelter_id: Any) -> Dict[str, Any]:
        state = self._state()
        row = self._find(state, shelter_id)
        self._refresh_plan(row)
        self._save(state)
        return {
            "shelter_id": row["id"],
            "name": row["name"],
            "exposure": row["exposure"],
            "occupants": row["occupants"],
            "status": row["status"],
            "verified": bool(row["verified"]),
            "materials": [dict(item) for item in row["materials"]],
            "warnings": [dict(item) for item in row["warnings"]],
            "steps": [dict(item) for item in row["steps"]],
            "checklist": self.checklist(),
            "safety": dict(row["safety"]),
            "limits": LIMITS,
            "sources": self.sources(),
        }

    def checklist(self) -> List[Dict[str, str]]:
        return [dict(item) for item in CHECKLIST]

    def check(self, shelter_id: Any, key: Any, *, passed: Any, note: Any = "") -> Dict[str, Any]:
        state = self._state()
        row = self._find(state, shelter_id)
        check_key = _clean(key, 60).lower()
        if check_key not in CHECK_KEYS:
            raise ShelterError(
                "unknown check key. Use one of: " + ", ".join(CHECK_KEYS)
            )
        if not isinstance(passed, bool):
            raise ShelterError("check passed must be true or false")
        entry = {
            "key": check_key,
            "passed": passed,
            "note": _clean(note, MAX_TEXT),
            "at": utc_stamp(self.clock),
        }
        rows = [item for item in row.get("checks") or [] if item.get("key") != check_key]
        rows.append(entry)
        row["checks"] = rows[-MAX_CHECKS * 2 :]
        row["verified"] = False
        row["status"] = "planned"
        row["verified_at"] = ""
        row["verification"] = None
        self._add_log(
            row,
            "check",
            f"Check {check_key}: {'passed' if passed else 'failed'}.",
        )
        self._refresh_plan(row)
        self._save(state)
        self._log(
            "decision",
            "Shelter safety check recorded",
            f"{check_key}: {'passed' if passed else 'failed'}",
            shelter_id=row["id"],
        )
        return self.show(row["id"])

    def _latest_checks(self, row: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
        latest: Dict[str, Dict[str, Any]] = {}
        for item in row.get("checks") or []:
            key = str(item.get("key") or "")
            if key in CHECK_KEYS:
                latest[key] = dict(item)
        return latest

    def verify(self, shelter_id: Any, *, owner_confirmed: Any = False) -> Dict[str, Any]:
        state = self._state()
        row = self._find(state, shelter_id)
        self._refresh_plan(row)
        now = utc_stamp(self.clock)
        confirmed = owner_confirmed is True
        latest = self._latest_checks(row)
        missing = [key for key in CHECK_KEYS if key not in latest]
        failed = [key for key in CHECK_KEYS if key in latest and not latest[key].get("passed")]

        def _not_ready(status: str, message: str) -> Dict[str, Any]:
            row["status"] = status
            row["verified"] = False
            row["verified_at"] = ""
            row["verification"] = None
            self._add_log(row, "verify_attempt", f"{status}: {message}")
            self._save(state)
            return {
                "verified": False,
                "shelter_id": row["id"],
                "status": status,
                "message": message,
                "missing_checks": missing,
                "failed_checks": failed,
                "verification_note": VERIFICATION_NOTE,
                "warnings": [dict(item) for item in row["warnings"]],
                "safety": dict(row["safety"]),
                "limits": LIMITS,
                "shelter": self.show(row["id"]),
            }

        if failed:
            return _not_ready(
                "waiting_for_safety",
                "One or more safety checks failed. Fix the problem before using the "
                "shelter: " + ", ".join(failed)
                + (". Still missing: " + ", ".join(missing) if missing else ""),
            )
        if missing:
            return _not_ready(
                "waiting_for_checks",
                "Complete every safety check before owner verification. Still missing: "
                + ", ".join(missing),
            )
        if not confirmed:
            return _not_ready(
                "waiting_for_owner_confirmation",
                "Review the plan and add --owner-confirmed only when every check is "
                "true and you accept that this is temporary weather protection, not a "
                "safe room.",
            )

        row["status"] = "owner_recorded_ready"
        row["verified"] = True
        row["verified_at"] = now
        row["verification"] = {
            "owner_confirmed": True,
            "at": now,
            "verification_note": VERIFICATION_NOTE,
        }
        self._add_log(row, "verified", "Owner recorded all safety checks. Not a structural certification.")
        self._save(state)
        self._log(
            "decision",
            "Shelter owner checks recorded",
            f"Shelter {row['id']} marked owner_recorded_ready. Not a certification.",
            shelter_id=row["id"],
        )
        return {
            "verified": True,
            "shelter_id": row["id"],
            "status": row["status"],
            "message": VERIFICATION_NOTE,
            "verification_note": VERIFICATION_NOTE,
            "missing_checks": [],
            "failed_checks": [],
            "warnings": [dict(item) for item in row["warnings"]],
            "safety": dict(row["safety"]),
            "limits": LIMITS,
            "shelter": self.show(row["id"]),
        }

    # -- reads ------------------------------------------------------------
    def show(self, shelter_id: Any) -> Dict[str, Any]:
        state = self._state()
        row = self._find(state, shelter_id)
        out = dict(row)
        out["checklist"] = self.checklist()
        out["latest_checks"] = self._latest_checks(row)
        out["limits"] = LIMITS
        out["verification_note"] = VERIFICATION_NOTE
        return out

    def list_shelters(self, limit: int = 50) -> List[Dict[str, Any]]:
        try:
            count = max(1, int(limit))
        except (TypeError, ValueError):
            count = 50
        state = self._state()
        rows = []
        for row in state["shelters"][-count:]:
            rows.append(
                {
                    "id": row.get("id"),
                    "name": row.get("name"),
                    "exposure": row.get("exposure"),
                    "occupants": row.get("occupants"),
                    "zone": row.get("zone"),
                    "created_at": row.get("created_at"),
                    "status": row.get("status"),
                    "verified": bool(row.get("verified")),
                }
            )
        return rows

    def status(self) -> Dict[str, Any]:
        state = self._state()
        rows = state["shelters"]
        by_status: Dict[str, int] = {}
        for row in rows:
            key = str(row.get("status") or "planned")
            by_status[key] = by_status.get(key, 0) + 1
        return {
            "ok": True,
            "total": len(rows),
            "by_status": by_status,
            "shelters": self.list_shelters(20),
            "checklist": self.checklist(),
            "limits": LIMITS,
            "verification_note": VERIFICATION_NOTE,
            "note": (
                "OffGrid cannot certify structural safety. A scavenged shelter is "
                "temporary weather protection only, not a safe room."
            ),
        }

    def safety(self, exposure: Any = "") -> Dict[str, Any]:
        chosen = _clean(exposure, 20).lower()
        if chosen and chosen not in EXPOSURES:
            raise ShelterError("exposure must be rain, wind, cold, heat, flood or sun")
        block = self._safety_for_exposure(chosen or "rain")
        block["limits"] = LIMITS
        block["verification_note"] = VERIFICATION_NOTE
        return block

    def sources(self) -> List[Dict[str, str]]:
        return source_records(SOURCE_IDS)

    # -- formatting -------------------------------------------------------
    def format_shelter(self, row: Mapping[str, Any]) -> str:
        lines = [
            f"Shelter {row.get('name', '')} [{row.get('id', '')}]",
            f"  Exposure: {row.get('exposure', '')}; occupants: {row.get('occupants', 1)}"
            + (f"; zone: {row.get('zone')}" if row.get("zone") else ""),
            f"  Status: {row.get('status', 'planned')} (verified: {'yes' if row.get('verified') else 'no'})",
        ]
        if row.get("note"):
            lines.append(f"  Note: {row['note']}")
        materials = row.get("materials") or []
        lines.append(f"Materials ({len(materials)}):")
        if not materials:
            lines.append("  - none listed yet")
        for item in materials:
            lines.append(
                f"  - {item.get('quantity', 1):g} x {item.get('name', '')} "
                f"({item.get('kind', 'other')})"
            )
            if item.get("condition"):
                lines.append(f"    condition: {item['condition']}")
            for hazard in item.get("hazards") or []:
                lines.append(f"    hazard: {hazard}")
        warnings = row.get("warnings") or []
        if warnings:
            lines.append(f"Warnings ({len(warnings)}):")
            for warning in warnings:
                lines.append(f"  - {warning.get('hazard', 'Warning')}: {warning.get('why', '')}")
                lines.append(f"    Safe procedure: {warning.get('safe_procedure', '')}")
                lines.append(f"    Stop and get help: {warning.get('stop_and_get_help', '')}")
        steps = row.get("steps") or []
        if steps:
            lines.append("Steps:")
            for step in steps:
                lines.append(f"  {step.get('number')}. {step.get('title')}: {step.get('detail')}")
        checks = row.get("latest_checks") or self._latest_checks(row)
        lines.append("Safety checks:")
        for item in CHECKLIST:
            entry = checks.get(item["key"])
            if not entry:
                mark = "[ ]"
            elif entry.get("passed"):
                mark = "[x]"
            else:
                mark = "[!]"
            lines.append(f"  {mark} {item['key']}: {item['label']}")
        lines.append("Limits: " + LIMITS)
        lines.append("Note: " + VERIFICATION_NOTE)
        return "\n".join(lines)

    def format_status(self, data: Mapping[str, Any]) -> str:
        lines = [
            f"Shelters saved: {data.get('total', 0)}",
            str(data.get("note", "")),
        ]
        rows = data.get("shelters") or []
        for row in rows:
            lines.append(
                f"  - {row.get('id')}  {row.get('name')}  exposure={row.get('exposure')}  "
                f"status={row.get('status')}"
            )
        if not rows:
            lines.append("  No shelters saved yet. Run: offgrid shelter create \"Backup tarp\" --exposure rain")
        lines.append("Limits: " + LIMITS)
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "create",
            "material-add",
            "plan",
            "check",
            "verify",
            "show",
            "list",
            "status",
            "safety",
            "sources",
        ],
        help="create, material-add, plan, check, verify, show, list, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="shelter id, name or note")
    parser.add_argument("--shelter", default="", help="shelter id")
    parser.add_argument("--name", default="", help="shelter or material name")
    parser.add_argument(
        "--exposure",
        default="rain",
        help="rain, wind, cold, heat, flood or sun (default rain)",
    )
    parser.add_argument("--occupants", type=int, default=1, help="number of people (1 to 50)")
    parser.add_argument("--zone", default="", help="short place label, for example back yard")
    parser.add_argument(
        "--kind",
        default="other",
        help="material kind: " + ", ".join(KINDS),
    )
    parser.add_argument("--quantity", type=float, default=1.0, help="material quantity")
    parser.add_argument("--condition", default="", help="material condition note")
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--key", default="", help="check key from the checklist")
    parser.add_argument("--pass", dest="pass_check", action="store_true", help="check passed")
    parser.add_argument("--fail", dest="fail_check", action="store_true", help="check failed")
    parser.add_argument(
        "--owner-confirmed",
        dest="owner_confirmed",
        action="store_true",
        help="verify: owner confirms every check is true and this is temporary shelter",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _fail(message: str, as_json: bool, code: int) -> int:
    if as_json:
        _print_json({"ok": False, "error": message})
    else:
        print(message)
    return code


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    value = _clean(getattr(args, "value", ""), 240)
    builder = ShelterBuilder(workspace)
    try:
        if action == "sources":
            rows = builder.sources()
            if as_json:
                _print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
            return 0
        if action == "safety":
            data = builder.safety(value or getattr(args, "exposure", ""))
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(f"{data.get('hazard', 'Safety')}: {data['why']}")
                print("Recognize: " + data["recognize"])
                print("Safe procedure: " + data["safe_procedure"])
                print("Stop and get help: " + data["stop_and_get_help"])
                print("Limits: " + LIMITS)
            return 0
        if action == "status":
            data = builder.status()
            if as_json:
                _print_json(data)
            else:
                print(builder.format_status(data))
            return 0
        if action == "list":
            rows = builder.list_shelters()
            if as_json:
                _print_json({"ok": True, "shelters": rows, "count": len(rows)})
            else:
                if not rows:
                    print("No shelters saved yet.")
                for row in rows:
                    print(
                        f"- {row['id']}  {row['name']}  exposure={row['exposure']}  "
                        f"occupants={row['occupants']}  status={row['status']}"
                    )
            return 0
        if action == "create":
            name = str(getattr(args, "name", "") or "").strip() or value
            if not name:
                return _fail("Use: offgrid shelter create \"Backup tarp\" --exposure rain", as_json, 2)
            data = builder.create(
                name,
                exposure=getattr(args, "exposure", "rain"),
                occupants=getattr(args, "occupants", 1),
                zone=getattr(args, "zone", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": True, "shelter": data, **data})
            else:
                print(builder.format_shelter(data))
                print("Shelter plan saved. Add materials, then run: offgrid shelter plan " + data["id"])
            return 0
        if action == "material-add":
            ident = str(getattr(args, "shelter", "") or "").strip() or value
            if not ident:
                return _fail("Use: offgrid shelter material-add SHELTER_ID --name Tarp --kind tarp", as_json, 2)
            material = builder.add_material(
                ident,
                getattr(args, "name", ""),
                kind=getattr(args, "kind", "other"),
                quantity=getattr(args, "quantity", 1.0),
                condition=getattr(args, "condition", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": True, "material": material, **material})
            else:
                print(
                    f"Added {material['quantity']:g} x {material['name']} ({material['kind']}) "
                    f"to shelter {ident}."
                )
                for hazard in material.get("hazards") or []:
                    print("  Hazard: " + hazard)
            return 0
        if action == "plan":
            ident = str(getattr(args, "shelter", "") or "").strip() or value
            if not ident:
                return _fail("Use: offgrid shelter plan SHELTER_ID", as_json, 2)
            data = builder.plan(ident)
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print(f"Shelter plan {data['name']} [{data['shelter_id']}] - {data['exposure']}")
                print("Warnings:")
                for warning in data["warnings"]:
                    print(f"  - {warning['hazard']}: {warning['why']}")
                    print("    Safe procedure: " + warning["safe_procedure"])
                    print("    Stop and get help: " + warning["stop_and_get_help"])
                print("Steps:")
                for step in data["steps"]:
                    print(f"  {step['number']}. {step['title']}: {step['detail']}")
                print("Note: " + VERIFICATION_NOTE)
                print("Limits: " + LIMITS)
            return 0
        if action == "check":
            ident = str(getattr(args, "shelter", "") or "").strip() or value
            key = str(getattr(args, "key", "") or "").strip()
            if not ident or not key:
                return _fail(
                    "Use: offgrid shelter check SHELTER_ID --key KEY --pass|--fail",
                    as_json,
                    2,
                )
            passed = bool(getattr(args, "pass_check", False))
            failed = bool(getattr(args, "fail_check", False))
            if passed == failed:
                return _fail("Choose exactly one of --pass or --fail.", as_json, 2)
            data = builder.check(ident, key, passed=passed, note=getattr(args, "note", ""))
            if as_json:
                _print_json({"ok": True, "shelter": data, **data})
            else:
                print(f"Check {key} recorded as {'passed' if passed else 'failed'}.")
            return 0
        if action == "verify":
            ident = str(getattr(args, "shelter", "") or "").strip() or value
            if not ident:
                return _fail("Use: offgrid shelter verify SHELTER_ID --owner-confirmed", as_json, 2)
            data = builder.verify(
                ident, owner_confirmed=bool(getattr(args, "owner_confirmed", False))
            )
            if as_json:
                _print_json({"ok": bool(data["verified"]), **data})
            elif data["verified"]:
                print(f"Shelter {ident} status: {data['status']}.")
                print(data["verification_note"])
                print("Limits: " + LIMITS)
            else:
                print(f"Not ready: {data['status']}.")
                print(data["message"])
            return 0 if data["verified"] else 1
        if action == "show":
            ident = str(getattr(args, "shelter", "") or "").strip() or value
            if not ident:
                return _fail("Use: offgrid shelter show SHELTER_ID", as_json, 2)
            data = builder.show(ident)
            if as_json:
                _print_json({"ok": True, "shelter": data, **data})
            else:
                print(builder.format_shelter(data))
            return 0
        return _fail("Unknown shelter action.", as_json, 2)
    except ShelterRefused as exc:
        return _fail(f"Shelter action refused: {exc}", as_json, 1)
    except ShelterError as exc:
        return _fail(f"Shelter could not finish: {exc}", as_json, 2)
    except OSError as exc:
        return _fail(f"Shelter could not finish: {exc}", as_json, 2)


__all__ = [
    "CHECK_KEYS",
    "CHECKLIST",
    "EXPOSURES",
    "KINDS",
    "LIMITS",
    "ShelterBuilder",
    "ShelterError",
    "ShelterRefused",
    "VERIFICATION_NOTE",
    "add_arguments",
    "handle_cli",
]
