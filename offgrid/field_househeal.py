"""House That Heals Itself: local detect, reroute, guide and verify flow.

This tool helps an owner walk through a home fault in four steps:

* **Detect**: record a fault and classify it into a plain category.
* **Reroute**: choose a safe temporary option, such as a battery for a power
  cut or a generator placed outdoors.  OffGrid never switches or reroutes
  anything itself.
* **Guide**: follow short owner steps.  Gas, carbon monoxide, fire, smoke and
  mains electrical hazards stop the flow and tell you to get help.
* **Verify**: record owner checks, a qualified sign-off where required, and a
  photo-verified swap when a part was replaced.

A "photo-verified swap" means two owner photos (before and after) were copied,
hashed and the owner confirmed the after photo shows the new part.  OffGrid
does not analyze the photos and does not certify that the work is safe.

All advice is general guidance from verified official sources in
``field_sources``.  No network, cloud, account or telemetry is used.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .field_log import FieldLogError, record as log_record
from .field_sources import source_records
from .path_safety import is_link_like
from .private import ensure_private_dir
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
STATE_FILENAME = "househeal.json"
PHOTO_DIRECTORY = ".offgrid/field/househeal/photos"
SCHEMA_VERSION = 1

MAX_PHOTO_BYTES = 20 * 1024 * 1024
MAX_TEXT = 600
MAX_NOTE = 600
MAX_INCIDENTS = 500

LIMITS = (
    "OffGrid does not perform physical switching, rerouting, electrical or gas "
    "work, or repairs and does not certify work as safe. It organizes owner "
    "steps and records. It does not analyze photos: photo-verified means both "
    "photos were copied and hashed and the owner confirmed the after photo "
    "shows the new part. No real sensors were tested. For gas, carbon "
    "monoxide, fire, smoke, flooded outlets or downed lines, get to a safe "
    "place and call local emergency services or a qualified professional."
)

SOURCE_IDS = (
    "ready-power-outages",
    "redcross-generator-safety",
    "cdc-co",
    "cpsc-generator",
    "cdc-water-safe",
    "cdc-water-advisory",
    "nws-cold",
    "nws-heat",
    "usfa-smoke-alarms",
    "osha-1910-333",
    "medlineplus-first-aid",
)

QUALIFIED_CATEGORIES = {"gas", "co", "fire", "smoke", "electrical"}
CRITICAL_CATEGORIES = {"gas", "co", "fire", "smoke"}

VERIFICATION_NOTE = (
    "Owner-recorded verification, not a safety certification. "
    "OffGrid did not inspect the work."
)

PHOTO_NOTE = (
    "Photos are copied and hashed only. OffGrid does not analyze or judge the "
    "image. Photo-verified means you confirmed the after photo shows the new part."
)


class HouseHealError(ValueError):
    """A house recovery step or record that the user can fix."""


class HouseHealRefused(HouseHealError):
    """A refused unsafe option or an incomplete verification."""


def _clean(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _state_path(root: Path) -> Path:
    return root / STATE_DIRECTORY / STATE_FILENAME


def _empty_state() -> Dict[str, Any]:
    return {"version": SCHEMA_VERSION, "incidents": []}


def _load_state(root: Path) -> Dict[str, Any]:
    raw = read_private_json(root, _state_path(root))
    state = _empty_state()
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return state
    incidents = raw.get("incidents")
    if isinstance(incidents, list):
        state["incidents"] = [
            dict(item) for item in incidents[-MAX_INCIDENTS:] if isinstance(item, Mapping)
        ]
    return state


def _safe_extension(path: Path) -> str:
    suffix = path.suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        return suffix
    return ".bin"


def _safety(
    why: str,
    recognize: str,
    safe_procedure: str,
    stop_and_get_help: str,
    source_ids: List[str],
) -> Dict[str, Any]:
    return {
        "why": why,
        "recognize": recognize,
        "safe_procedure": safe_procedure,
        "stop_and_get_help": stop_and_get_help,
        "sources": source_records(source_ids),
    }


def _classify(fault: str, evidence: str = "") -> str:
    text = f" {fault} {evidence} ".lower()
    if re.search(
        r"\b(gas leak|gas smell|smell of gas|smells like gas|propane|natural gas|"
        r"rotten egg|hissing gas|gas line)\b",
        text,
    ):
        return "gas"
    if re.search(
        r"\b(carbon monoxide|co alarm|co detector|co leak|co poisoning|"
        r"monoxide alarm|monoxide detector)\b",
        text,
    ) or re.search(r"\bco\b", text):
        return "co"
    if re.search(r"\b(fire|smoke|burning smell|flames|smoldering|smoulder)\b", text):
        return "fire"
    if re.search(
        r"\b(breaker|outlet|wiring|wire|shock|spark\w*|short circuit|"
        r"electric\w*|fuse|panel|mains|socket)\b",
        text,
    ):
        return "electrical"
    if re.search(
        r"\b(power loss|power cut|outage|blackout|no power|power is out|"
        r"power out|lost power|electricity is out)\b",
        text,
    ):
        return "power-loss"
    if re.search(r"\b(well pump|no water|water pressure|water loss|pump failure)\b", text):
        return "well-pump"
    if re.search(
        r"\b(water leak|leak|leaking|pipe burst|burst pipe|dripping|"
        r"wet ceiling|wet floor|plumbing)\b",
        text,
    ):
        return "water-leak"
    if re.search(r"\b(freeze|freezing|frozen|frost|pipe ice|ice dam)\b", text):
        return "freeze"
    if re.search(r"\b(heat wave|too hot|overheat|hot house|extreme heat|heater? fail)\b", text):
        return "heat"
    if re.search(r"\b(generator|genny|inverter|backup power)\b", text):
        return "generator"
    return "other"


CATEGORY_LABELS = {
    "gas": "Gas leak",
    "co": "Carbon monoxide",
    "fire": "Fire or smoke",
    "electrical": "Electrical fault",
    "power-loss": "Power loss",
    "water-leak": "Water leak",
    "freeze": "Freezing",
    "heat": "Extreme heat",
    "well-pump": "Well pump or water loss",
    "generator": "Generator problem",
    "other": "Other fault",
}


def _category_safety(category: str) -> Dict[str, Any]:
    if category == "gas":
        return _safety(
            "A gas leak can cause a fire, an explosion or carbon monoxide poisoning.",
            "Rotten-egg smell, hissing near a gas line or meter, dizziness, headache or nausea.",
            (
                "Get everyone out and away from the building. Do not switch lights, "
                "appliances or phones inside and do not use flames. From a safe place "
                "outside, call the gas utility, the fire department or local emergency "
                "services. Do not re-enter until they say it is safe."
            ),
            (
                "Call local emergency services and the gas utility from a safe place "
                "outside. Do not re-enter the building."
            ),
            ["cdc-co", "medlineplus-first-aid", "usfa-smoke-alarms"],
        )
    if category == "co":
        return _safety(
            "Carbon monoxide is an invisible, odorless gas that can kill.",
            (
                "Carbon monoxide alarm sounding, headache, dizziness, weakness, nausea, "
                "confusion or fainting, especially near a fuel-burning device."
            ),
            (
                "Move everyone to fresh air at once. Call local emergency services from "
                "a safe place and say you suspect carbon monoxide. Do not re-enter "
                "until the fire department or utility says it is safe. Never run a "
                "generator or other fuel-burning device indoors or in an enclosed space."
            ),
            "Get to fresh air and call local emergency services. Do not re-enter.",
            ["cdc-co", "cpsc-generator", "medlineplus-first-aid"],
        )
    if category == "fire":
        return _safety(
            "Fire and smoke can spread fast and smoke can harm you within minutes.",
            "Flames, smoke, a burning smell or a smoke alarm sounding.",
            (
                "Get everyone out and stay out. Use the stairs, not an elevator. Call "
                "local emergency services from a safe place. Do not re-enter for people, "
                "pets or belongings; tell the firefighters if someone is inside. Never "
                "use a gas stove or oven to heat the home."
            ),
            "Get out, stay out and call local emergency services.",
            ["usfa-smoke-alarms", "cdc-co", "medlineplus-first-aid"],
        )
    if category == "electrical":
        return _safety(
            "Mains electricity can shock, burn or start a fire. Wet wiring and damaged "
            "panels make it worse.",
            "Sparks, a burning smell, scorch marks, a tripped breaker that will not "
            "reset, tingling on a metal surface or water near an outlet or panel.",
            (
                "Stay clear and do not touch wet, damaged or sparking wiring. Do not "
                "open a breaker panel or replace parts yourself. If smoke, sparks or "
                "fire are present, get out and call local emergency services. Otherwise "
                "call a qualified electrician or the utility. Use only qualified "
                "workers for hazardous electrical work."
            ),
            "Call a qualified electrician or the utility. Call local emergency services "
            "for smoke, sparks, fire or a shock injury.",
            ["osha-1910-333", "usfa-smoke-alarms", "medlineplus-first-aid"],
        )
    if category == "power-loss":
        return _safety(
            "A power outage can spoil food and medicine and remove heat, cooling or "
            "medical devices. Generators can cause carbon monoxide poisoning, electric "
            "shock or fire if used the wrong way.",
            (
                "Lights and outlets are off, the refrigerator is warming, or a medical "
                "device stops working. A generator running indoors, in a garage or near "
                "a window is an immediate carbon monoxide danger."
            ),
            (
                "Keep freezers and refrigerators closed. Use flashlights, not candles. "
                "Unplug appliances and electronics. Put a generator outdoors at least "
                "20 feet from windows, doors and attached garages; plug appliances "
                "directly with heavy-duty cords and never plug a generator into a wall "
                "outlet or house wiring. Install working carbon monoxide detectors on "
                "every level. Never use a gas stove or oven to heat the home. Check "
                "with local officials about warming or cooling centers."
            ),
            (
                "Call local emergency services for a medical emergency or downed power "
                "lines. Go to a community warming or cooling center if the home is too "
                "cold or too hot."
            ),
            [
                "ready-power-outages",
                "redcross-generator-safety",
                "cdc-co",
                "cpsc-generator",
                "nws-cold",
                "nws-heat",
            ],
        )
    if category == "water-leak":
        return _safety(
            "Water can damage the building, cause mold and create an electric shock "
            "hazard near outlets or a breaker panel.",
            (
                "Dripping, hissing, a wet ceiling or floor, bubbling paint or a musty "
                "smell. Water near an outlet, panel or extension cord is dangerous."
            ),
            (
                "Keep everyone away from wet electrical equipment. If water is near an "
                "outlet, panel or cord, do not touch it; get out and call local "
                "emergency services or the utility. If it is safe and reachable, close "
                "the main water valve by hand. Contain a clean drip with towels and "
                "call a plumber. Do not open walls or do wiring yourself."
            ),
            (
                "If water is near electricity, a ceiling is bulging or you cannot stop "
                "the flow safely, get out and call local emergency services or a "
                "qualified professional."
            ),
            ["cdc-water-safe", "cdc-water-advisory", "osha-1910-333", "medlineplus-first-aid"],
        )
    if category == "freeze":
        return _safety(
            "Freezing temperatures can burst pipes and cause hypothermia.",
            "No water or only a trickle, frost on pipes, a cold home or numb hands and feet.",
            (
                "Move to a safe warm place or a community warming center. Never use a "
                "gas stove, oven, charcoal grill or fuel-burning device indoors for "
                "heat. If it is safe, keep the home warm and follow local guidance on "
                "protecting pipes. Do not thaw pipes with an open flame."
            ),
            (
                "Call local emergency services for confusion, severe shivering or "
                "unconsciousness. Call a plumber for frozen or burst pipes."
            ),
            ["nws-cold", "ready-power-outages", "cdc-co", "medlineplus-first-aid"],
        )
    if category == "heat":
        return _safety(
            "Extreme heat can cause heat illness, especially for older adults, children "
            "and people who are sick.",
            "Hot indoor air, heavy sweating, weakness, dizziness, headache, nausea or confusion.",
            (
                "Move to a cooler place or a community cooling center. Drink water and "
                "rest. Use fans or air conditioning only if power is safe. Check on "
                "neighbors. Never leave people or pets in a parked car."
            ),
            (
                "Call local emergency services for confusion, fainting, hot skin or "
                "trouble breathing. Go to a cooling center if the home is too hot."
            ),
            ["nws-heat", "medlineplus-first-aid", "ready-power-outages"],
        )
    if category == "well-pump":
        return _safety(
            "Losing a well pump or water supply can leave the home without safe water "
            "for drinking, cooking and sanitation.",
            "No water, low pressure, a pump that will not run or a boil-water notice.",
            (
                "Use stored safe water first. Follow any local boil-water or do-not-use "
                "notice exactly. If you are not sure water is safe, treat it by "
                "boiling as directed by your health department. Do not drink untested "
                "surface water or water with fuel or chemical odors."
            ),
            (
                "Call a qualified well or pump professional. Call your local health "
                "department or emergency services if you have no safe water."
            ),
            ["cdc-water-safe", "cdc-water-advisory", "ready-power-outages"],
        )
    if category == "generator":
        return _safety(
            "Portable generators can cause carbon monoxide poisoning, electric shock "
            "or fire if placed or connected the wrong way.",
            (
                "Generator running indoors, in a garage or near a window or door; a "
                "generator plugged into a wall outlet; wet generator; refueling while hot."
            ),
            (
                "Run generators outdoors at least 20 feet from windows, doors and "
                "attached garages. Keep the generator dry and do not touch it with wet "
                "hands. Plug appliances directly with heavy-duty cords; never plug a "
                "generator into a wall outlet or house wiring. For a permanent house "
                "connection, have an electrician install a power transfer switch. "
                "Turn off and cool the generator before refueling."
            ),
            (
                "Move to fresh air and call local emergency services if anyone feels "
                "dizzy, weak or sick. Call a qualified electrician for a house "
                "connection."
            ),
            ["cpsc-generator", "cdc-co", "ready-power-outages", "redcross-generator-safety"],
        )
    return _safety(
        "An unfamiliar fault can be dangerous. Smells, sparks, smoke, gas or water "
        "near electricity need a professional.",
        "Any new smell, noise, leak, spark, heat or damaged part you cannot explain.",
        (
            "Keep people away. Shut off a valve or breaker only if you know how and it "
            "is safe to reach. Do not open panels, cut wires or work on gas lines. "
            "Call a qualified professional."
        ),
        "Call local emergency services if there is fire, smoke, gas, shock or an injury.",
        ["medlineplus-first-aid", "osha-1910-333"],
    )


EMERGENCY_STEPS: Dict[str, List[Dict[str, str]]] = {
    "gas": [
        {
            "title": "Get everyone out",
            "detail": (
                "Leave the building and move away from the area. Do not switch lights, "
                "appliances or phones inside and do not use flames."
            ),
        },
        {
            "title": "Call for help from outside",
            "detail": (
                "From a safe place, call local emergency services, the fire department "
                "and the gas utility. Follow their instructions."
            ),
        },
        {
            "title": "Do not re-enter",
            "detail": "Wait until professionals say the building is safe.",
        },
    ],
    "co": [
        {
            "title": "Move to fresh air",
            "detail": "Get everyone outside or to fresh air at once. Do not stay to open windows.",
        },
        {
            "title": "Call local emergency services",
            "detail": (
                "Call from a safe place and say you suspect carbon monoxide exposure. "
                "Do not re-enter until the fire department or utility says it is safe."
            ),
        },
        {
            "title": "Keep fuel-burning devices out of enclosed spaces",
            "detail": (
                "Never run a generator, camp stove, charcoal grill or fuel-burning "
                "heater indoors or in a garage."
            ),
        },
    ],
    "fire": [
        {
            "title": "Get out and stay out",
            "detail": "Use the stairs, not an elevator. Do not stop for belongings.",
        },
        {
            "title": "Call local emergency services",
            "detail": "Call from a safe place and tell them if anyone is still inside.",
        },
        {
            "title": "Do not re-enter",
            "detail": "Wait for the fire department. Never go back inside for people, pets or things.",
        },
    ],
}

# Safe reroute choices.  Each option has a title, owner steps and a plain note.
REROUTE_OPTIONS: Dict[str, Dict[str, Dict[str, Any]]] = {
    "power-loss": {
        "battery": {
            "title": "Use charged batteries and power stations",
            "steps": [
                "Use charged power stations, battery lights and flashlights for critical loads.",
                "Follow the battery or power station maker's instructions. Never plug a power station into house wiring.",
                "Keep freezers and refrigerators closed and unplug sensitive electronics.",
            ],
            "note": "Batteries do not make house wiring safe to backfeed.",
        },
        "generator": {
            "title": "Use a generator outdoors only",
            "steps": [
                "Put the generator outdoors at least 20 feet from windows, doors and attached garages.",
                "Keep the generator dry. Plug appliances directly with heavy-duty cords.",
                "Never plug the generator into a wall outlet or house wiring. Use an electrician-installed transfer switch for a permanent connection.",
                "Install or check working carbon monoxide detectors on every level.",
            ],
            "note": "Never use a gas stove or oven to heat the home.",
        },
        "warming-center": {
            "title": "Go to a community warming location",
            "steps": [
                "Check with local officials for an open warming center or a neighbor with safe heat.",
                "Take medicines, warm clothes, water and a phone charger.",
                "Tell someone where you are going and when you arrive.",
            ],
            "note": "Go if the home is too cold or someone has a medical need.",
        },
        "cooling-center": {
            "title": "Go to a community cooling location",
            "steps": [
                "Check with local officials for an open cooling center or a cooler place to stay.",
                "Take water, medicines and a phone charger.",
                "Never leave people or pets in a parked car.",
            ],
            "note": "Go if the home is too hot or someone feels ill from heat.",
        },
        "community": {
            "title": "Ask the community for help",
            "steps": [
                "Check on neighbors and ask for a safe place to charge a phone or keep medicine cold.",
                "Call local officials about warming or cooling locations near you.",
            ],
            "note": "A community site may have power, heat or cooling.",
        },
        "none": {
            "title": "Wait safely with no reroute",
            "steps": [
                "Keep freezers and refrigerators closed. Use flashlights, not candles.",
                "Unplug appliances and electronics to avoid surge damage.",
                "Call local emergency services for a medical emergency or downed power lines.",
            ],
            "note": "Waiting is only safe if the home is not too cold or too hot.",
        },
        "replace-battery": {
            "title": "Replace the backup battery",
            "steps": [
                "Use a battery that matches the maker's model and instructions. Do not force or modify it.",
                "Take a before photo, make the swap following the maker's instructions, then take an after photo.",
                "Record a photo-verified swap before you mark this incident verified.",
            ],
            "note": "Photo verification records the swap; it does not prove the work is safe.",
            "requires_swap": True,
        },
    },
    "water-leak": {
        "shut-main-if-safe": {
            "title": "Close the main water valve if it is safe to reach",
            "steps": [
                "Keep away from wet outlets, cords and the breaker panel.",
                "If the main valve is safe to reach, turn it clockwise by hand to close it.",
                "Open a low faucet to drain remaining water and call a plumber.",
            ],
            "note": "If water is near electricity, do not touch anything; get out and call for help.",
        },
        "contain": {
            "title": "Contain a clean drip",
            "steps": [
                "Keep away from wet electrical equipment.",
                "Use towels or a bucket on a clean drip away from outlets.",
                "Call a plumber if it does not stop or you cannot find the source.",
            ],
            "note": "Never stand in water to reach a breaker panel.",
        },
        "plumber": {
            "title": "Call a plumber",
            "steps": [
                "Keep people away from the wet area and from electrical equipment.",
                "Call a plumber and describe where the water is coming from.",
                "Move valuables only if it is safe.",
            ],
            "note": "Do not open walls or do wiring yourself.",
        },
        "replace-fitting": {
            "title": "Replace the leaking fitting",
            "steps": [
                "Close the main valve first if it is safe and reachable.",
                "Take a before photo, replace the fitting, then take an after photo.",
                "Record the swap and have a plumber check any work near electricity.",
            ],
            "note": "Photo verification records the swap; it does not prove the work is safe.",
            "requires_swap": True,
        },
    },
    "well-pump": {
        "stored-water": {
            "title": "Use stored safe water",
            "steps": [
                "Use stored safe water for drinking, cooking and hygiene first.",
                "Follow any local boil-water or do-not-use notice exactly.",
                "If water is not known to be safe, boil it as directed by your health department.",
            ],
            "note": "Do not drink untested surface water or water with fuel or chemical odors.",
        },
        "community-water": {
            "title": "Get water from a safe community point",
            "steps": [
                "Check with local officials about water distribution points.",
                "Take clean containers that never held toxic chemicals.",
                "Follow any boil-water notice for the water you receive.",
            ],
            "note": "Never use a container that held fuel, pesticides or other chemicals for drinking water.",
        },
        "professionals": {
            "title": "Call a well or pump professional",
            "steps": [
                "Call a qualified well or pump professional.",
                "Do not open the pump or electrical controls yourself.",
                "Use stored safe water until the repair is complete.",
            ],
            "note": "Mains power to a pump can shock; keep out of the controls.",
        },
        "replace-pump": {
            "title": "Replace the pump with a qualified professional",
            "steps": [
                "Call a qualified well or pump professional for the replacement.",
                "Take a before photo, let the professional make the swap, then take an after photo.",
                "Record a photo-verified swap before you mark this incident verified.",
            ],
            "note": "A photo records the swap; it does not prove the work is safe.",
            "requires_swap": True,
        },
    },
    "freeze": {
        "safe-heat": {
            "title": "Keep warm safely and protect pipes",
            "steps": [
                "Stay in the warmest safe part of the home or go to a warming center.",
                "Use only safe primary heat. Never use a gas stove, oven, charcoal grill or fuel-burning device indoors for heat.",
                "If local guidance says to, open cabinet doors and let a faucet drip.",
                "Do not thaw pipes with an open flame.",
            ],
            "note": "Go to a warming center if the home is too cold.",
        },
        "community": {
            "title": "Go to a community warming location",
            "steps": [
                "Check with local officials for an open warming center.",
                "Take warm clothes, medicines and water.",
                "Tell someone where you are going.",
            ],
            "note": "Go if the home is too cold or someone feels unwell.",
        },
        "plumber": {
            "title": "Call a plumber for frozen or burst pipes",
            "steps": [
                "Shut the main water valve if a pipe has burst and it is safe to reach.",
                "Call a plumber. Do not open walls around wiring.",
                "Use stored water until it is fixed.",
            ],
            "note": "Keep away from wet electrical equipment.",
        },
    },
    "heat": {
        "community-cooling": {
            "title": "Go to a community cooling location",
            "steps": [
                "Check with local officials for an open cooling center.",
                "Take water, medicines and a phone charger.",
                "Check on neighbors who may need help.",
            ],
            "note": "Never leave people or pets in a parked car.",
        },
        "safe-cooling": {
            "title": "Cool the home safely",
            "steps": [
                "Close curtains or blinds against direct sun and use fans only with safe power.",
                "Drink water and rest in the coolest room.",
                "Never run a generator or fuel-burning device indoors for power or cooling.",
            ],
            "note": "Move to a cooling center if the home stays too hot.",
        },
    },
    "generator": {
        "outdoor-generator": {
            "title": "Move the generator outdoors",
            "steps": [
                "Turn the generator off if it is safe to do so, then move it outdoors at least 20 feet from windows, doors and attached garages.",
                "Keep the generator dry and do not touch it with wet hands.",
                "Plug appliances directly with heavy-duty cords; never plug it into a wall outlet or house wiring.",
                "Turn off and cool the generator before refueling.",
            ],
            "note": "Get everyone to fresh air and call emergency services if anyone feels dizzy, weak or sick.",
        },
        "electrician": {
            "title": "Call an electrician for house wiring",
            "steps": [
                "Plug appliances directly into the generator with heavy-duty cords for now.",
                "Do not plug the generator into a wall outlet or house wiring.",
                "Have a qualified electrician install a power transfer switch for a permanent connection.",
            ],
            "note": "Only qualified workers should connect a generator to house wiring.",
        },
        "stop-use": {
            "title": "Stop using the generator",
            "steps": [
                "Turn the generator off and let it cool before moving it.",
                "Store fuel safely in approved containers away from heat, sparks and flames.",
                "Get to fresh air and call local emergency services if anyone feels dizzy, weak or sick.",
            ],
            "note": "Use batteries or a community site until the generator is safe.",
        },
    },
    "other": {
        "qualified-help": {
            "title": "Call a qualified professional",
            "steps": [
                "Keep people away and do not open panels, cut wires or work on gas lines.",
                "If there is fire, smoke, gas, shock or an injury, get to a safe place and call local emergency services.",
                "Call a qualified professional for the fault.",
            ],
            "note": "Stop and get help if anything gets worse or you are unsure.",
        },
        "replace-part": {
            "title": "Replace the part with qualified help",
            "steps": [
                "Keep people away until a qualified professional says it is safe.",
                "Take a before photo, have the part replaced, then take an after photo.",
                "Record a photo-verified swap before you mark this incident verified.",
            ],
            "note": "Photo verification records the swap; it does not prove the work is safe.",
            "requires_swap": True,
        },
    },
}

UNSAFE_OPTION_WORDS = (
    "backfeed",
    "back-feed",
    "wall",
    "wall-outlet",
    "house-wiring",
    "oven",
    "gas-oven",
    "charcoal",
    "diy-gas",
    "diy-mains",
    "bypass",
    "bypass-breaker",
    "fuse",
    "ignore",
    "wet-panel",
    "rewire",
    "open-panel",
)


def _unsafe_option(option: str) -> bool:
    low = option.strip().lower()
    if not low:
        return False
    return any(word in low for word in UNSAFE_OPTION_WORDS)


class HouseHeal:
    """Local home fault record with safe reroute, guide and verify steps."""

    def __init__(self, root: Any, *, clock: Any = None) -> None:
        self.root = Path(root).expanduser()
        self.clock = clock
        self._state = _load_state(self.root)

    # -- state -------------------------------------------------------------
    def _save(self) -> None:
        path = _state_path(self.root)
        if not safe_state_path(self.root, path):
            raise HouseHealError("the house recovery state path is not safe to write")
        write_private_json(
            self.root,
            path,
            self._state,
            error_cls=HouseHealError,
            invalid_message="the house recovery state path is not safe to write",
            failure_prefix="the house recovery state could not be saved",
        )

    def _log(self, level: str, title: str, detail: str = "", **meta: Any) -> None:
        try:
            category = "alert" if level in ("warning", "critical") else "action"
            log_record(self.root, category, "house-heal", title, detail, meta=meta)
        except FieldLogError:
            pass

    def _find(self, incident_id: Any) -> Dict[str, Any]:
        ident = _clean(incident_id, 64)
        for incident in self._state["incidents"]:
            if incident.get("id") == ident:
                return incident
        raise HouseHealError(f"No incident with id {ident!r} is saved")

    def _latest_id(self) -> str:
        incidents = self._state["incidents"]
        if not incidents:
            raise HouseHealError(
                "No incident is saved yet. Start with: offgrid house-heal detect --fault \"power is out\""
            )
        return str(incidents[-1]["id"])

    def _steps_from(self, items: List[Any]) -> List[Dict[str, Any]]:
        steps: List[Dict[str, Any]] = []
        for index, item in enumerate(items):
            if isinstance(item, Mapping):
                title = _clean(item.get("title"), 160)
                detail = _clean(item.get("detail"), MAX_TEXT)
            else:
                title = _clean(item, 160)
                detail = ""
            steps.append(
                {
                    "number": index + 1,
                    "title": title,
                    "detail": detail,
                    "done": False,
                }
            )
        return steps

    def _default_steps(self, category: str) -> List[Dict[str, str]]:
        if category in EMERGENCY_STEPS:
            return list(EMERGENCY_STEPS[category])
        if category == "electrical":
            return [
                {
                    "title": "Stay clear of the electrical hazard",
                    "detail": "Do not touch wet, damaged or sparking wiring, outlets or panels.",
                },
                {
                    "title": "Get out and call for help if there is smoke, sparks or fire",
                    "detail": "Call local emergency services from a safe place.",
                },
                {
                    "title": "Call a qualified electrician or the utility",
                    "detail": "Only qualified workers should repair panels, breakers or wiring.",
                },
                {
                    "title": "Stop and get help if anything gets worse",
                    "detail": "If you are unsure, keep people away and call a professional.",
                },
            ]
        if category == "power-loss":
            return list(REROUTE_OPTIONS["power-loss"]["none"]["steps"])
        if category == "water-leak":
            return list(REROUTE_OPTIONS["water-leak"]["contain"]["steps"])
        if category == "well-pump":
            return list(REROUTE_OPTIONS["well-pump"]["stored-water"]["steps"])
        if category == "freeze":
            return list(REROUTE_OPTIONS["freeze"]["safe-heat"]["steps"])
        if category == "heat":
            return list(REROUTE_OPTIONS["heat"]["safe-cooling"]["steps"])
        if category == "generator":
            return list(REROUTE_OPTIONS["generator"]["outdoor-generator"]["steps"])
        return list(REROUTE_OPTIONS["other"]["qualified-help"]["steps"])

    # -- detect ------------------------------------------------------------
    def detect(
        self,
        fault: Any,
        *,
        zone: Any = "",
        evidence: Any = "",
        readings: Any = None,
        source: Any = "owner",
    ) -> Dict[str, Any]:
        fault_text = _clean(fault, 240)
        if not fault_text:
            raise HouseHealError("describe the fault in a few words")
        evidence_text = _clean(evidence, MAX_TEXT)
        zone_text = _clean(zone, 120)
        category = _classify(fault_text, evidence_text)
        safety = _category_safety(category)
        severity = "critical" if category in CRITICAL_CATEGORIES else (
            "warning" if category in ("electrical", "water-leak", "freeze", "heat", "generator", "well-pump") else "notice"
        )
        if category in CRITICAL_CATEGORIES:
            status = "stop_and_get_help"
        elif category == "electrical":
            status = "stop_and_get_help"
        else:
            status = "detected"
        steps = self._steps_from(self._default_steps(category))
        if category not in CRITICAL_CATEGORIES and category != "electrical":
            steps.append(
                {
                    "number": len(steps) + 1,
                    "title": "Stop and get help if anything gets worse",
                    "detail": (
                        "If you are unsure, see smoke, smell gas, or someone is hurt, "
                        "stop and call local emergency services or a qualified professional."
                    ),
                    "done": False,
                }
            )
        incident = {
            "id": uuid.uuid4().hex[:12],
            "fault": fault_text,
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "zone": zone_text,
            "evidence": evidence_text,
            "readings": readings if isinstance(readings, Mapping) else {},
            "source": _clean(source, 40) or "owner",
            "detected_at": utc_stamp(self.clock),
            "status": status,
            "severity": severity,
            "steps": steps,
            "completed_steps": [],
            "reroute": None,
            "swap_required": False,
            "swaps": [],
            "log": [
                {
                    "at": utc_stamp(self.clock),
                    "event": "detected",
                    "detail": f"Classified as {category}.",
                }
            ],
            "safety": safety,
            "verified": False,
            "verification": None,
        }
        self._state["incidents"].append(incident)
        self._save()
        self._log(
            "critical" if severity == "critical" else "warning",
            f"House fault detected: {CATEGORY_LABELS[category]}",
            fault_text,
            incident_id=incident["id"],
            category=category,
        )
        return dict(incident)

    # -- reroute -----------------------------------------------------------
    def reroute(self, incident_id: Any, *, option: Any = "") -> Dict[str, Any]:
        incident = self._find(incident_id)
        category = incident["category"]
        code = incident["id"]
        chosen = _clean(option, 60).lower().replace(" ", "-")

        if category in CRITICAL_CATEGORIES:
            raise HouseHealRefused(
                "This is a stop-and-get-help hazard. Follow the emergency steps and "
                "wait for professionals. OffGrid will not plan a reroute for "
                f"{CATEGORY_LABELS[category].lower()}."
            )
        options = REROUTE_OPTIONS.get(category) or REROUTE_OPTIONS["other"]
        if category == "electrical":
            if not chosen:
                return {
                    "incident_id": code,
                    "category": category,
                    "status": incident["status"],
                    "options": [
                        {
                            "option": "electrician",
                            "title": "Call a qualified electrician or the utility",
                            "note": _category_safety("electrical")["stop_and_get_help"],
                        }
                    ],
                    "chosen": None,
                    "steps": [dict(step) for step in incident["steps"]],
                    "safety": incident["safety"],
                    "note": "Stop and get help for electrical faults. OffGrid does not plan electrical repairs.",
                }
            if chosen not in ("electrician", "stop"):
                raise HouseHealRefused(
                    "Unsafe option for an electrical fault. Only a qualified electrician "
                    "or the utility should work on mains wiring. Stop and call for help."
                )
            incident["reroute"] = {
                "option": chosen,
                "title": "Call a qualified electrician or the utility",
                "at": utc_stamp(self.clock),
            }
            incident["status"] = "stop_and_get_help"
            incident["log"].append(
                {"at": utc_stamp(self.clock), "event": "reroute", "detail": f"Recorded stop option {chosen}."}
            )
            self._save()
            return {
                "incident_id": code,
                "category": category,
                "status": incident["status"],
                "options": [{"option": "electrician"}, {"option": "stop"}],
                "chosen": chosen,
                "steps": [dict(step) for step in incident["steps"]],
                "safety": incident["safety"],
                "note": "Stop and get help. OffGrid did not perform any electrical work.",
            }

        if not chosen:
            rows = []
            for name, item in options.items():
                rows.append(
                    {
                        "option": name,
                        "title": item["title"],
                        "note": item.get("note", ""),
                        "requires_swap": bool(item.get("requires_swap")),
                    }
                )
            return {
                "incident_id": code,
                "category": category,
                "status": incident["status"],
                "options": rows,
                "chosen": None,
                "steps": [dict(step) for step in incident["steps"]],
                "safety": incident["safety"],
                "note": "Pick a safe option with --option. OffGrid does not switch or reroute anything itself.",
            }

        if _unsafe_option(chosen):
            raise HouseHealRefused(
                "That reroute option is unsafe and was refused. Never backfeed house "
                "wiring, plug a generator into a wall outlet, use a gas oven or "
                "charcoal indoors for heat, or bypass safety devices."
            )
        if chosen not in options:
            allowed = ", ".join(sorted(options))
            raise HouseHealRefused(f"Unknown option for this fault. Choose one of: {allowed}")

        item = options[chosen]
        swap_required = bool(item.get("requires_swap")) or bool(incident.get("swaps"))
        incident["reroute"] = {
            "option": chosen,
            "title": item["title"],
            "at": utc_stamp(self.clock),
        }
        incident["swap_required"] = swap_required
        incident["status"] = "reroute_planned"
        base = list(item.get("steps") or [])
        if swap_required:
            base.append(
                {
                    "title": "Record a photo-verified swap",
                    "detail": (
                        "Take a before photo and an after photo, then run swap-add with "
                        "--confirm that the after photo shows the new part."
                    ),
                }
            )
        base.append(
            {
                "title": "Stop and get help if anything gets worse",
                "detail": (
                    "If you see smoke, smell gas, feel a shock or the person is hurt, "
                    "stop and call local emergency services."
                ),
            }
        )
        incident["steps"] = self._steps_from(base)
        incident["completed_steps"] = []
        incident["log"].append(
            {
                "at": utc_stamp(self.clock),
                "event": "reroute",
                "detail": f"Chose {chosen}: {item['title']}.",
            }
        )
        self._save()
        self._log(
            "action",
            f"House reroute planned: {item['title']}",
            f"Incident {code}",
            incident_id=code,
            option=chosen,
        )
        return {
            "incident_id": code,
            "category": category,
            "status": incident["status"],
            "options": [
                {
                    "option": name,
                    "title": row["title"],
                    "note": row.get("note", ""),
                    "requires_swap": bool(row.get("requires_swap")),
                }
                for name, row in options.items()
            ],
            "chosen": chosen,
            "title": item["title"],
            "steps": [dict(step) for step in incident["steps"]],
            "safety": incident["safety"],
            "note": (
                "Planned only. OffGrid did not switch, reroute or repair anything. "
                + str(item.get("note", ""))
            ).strip(),
        }

    # -- guide -------------------------------------------------------------
    def guide(self, incident_id: Any) -> Dict[str, Any]:
        incident = self._find(incident_id)
        return {
            "incident_id": incident["id"],
            "category": incident["category"],
            "category_label": incident["category_label"],
            "status": incident["status"],
            "severity": incident["severity"],
            "steps": [dict(step) for step in incident["steps"]],
            "safety": incident["safety"],
            "stop_and_get_help": incident["safety"]["stop_and_get_help"],
            "note": (
                "Follow these steps only while it is safe. Stop and get help if "
                "anything gets worse or you are unsure."
            ),
        }

    def complete_step(self, incident_id: Any, step: Any, *, note: Any = "") -> Dict[str, Any]:
        incident = self._find(incident_id)
        try:
            number = int(step)
        except (TypeError, ValueError):
            raise HouseHealError("step must be a step number") from None
        steps = incident.get("steps") or []
        match = next((item for item in steps if item.get("number") == number), None)
        if match is None:
            raise HouseHealError(f"step must be between 1 and {len(steps)}")
        match["done"] = True
        done = list(incident.get("completed_steps") or [])
        if number not in done:
            done.append(number)
        incident["completed_steps"] = sorted(done)
        incident["log"].append(
            {
                "at": utc_stamp(self.clock),
                "event": "step_done",
                "detail": f"Step {number} done: {match.get('title', '')}",
                "note": _clean(note, MAX_NOTE),
            }
        )
        self._save()
        return self.guide(incident["id"])

    # -- photo swaps -------------------------------------------------------
    def _copy_photo(self, source_value: Any, stem: str) -> Dict[str, Any]:
        if not str(source_value or "").strip():
            raise HouseHealError("give a photo path")
        source = Path(str(source_value)).expanduser()
        if is_link_like(source):
            raise HouseHealError("the photo must be a real file, not a symbolic link")
        if not source.is_file():
            raise HouseHealError("the photo file does not exist")
        try:
            data = source.read_bytes()
        except OSError as exc:
            raise HouseHealError(f"the photo could not be read: {exc}") from None
        if not data:
            raise HouseHealError("the photo file is empty")
        if len(data) > MAX_PHOTO_BYTES:
            raise HouseHealError("the photo is too large (maximum 20 MB)")
        digest = hashlib.sha256(data).hexdigest()
        directory = self.root / PHOTO_DIRECTORY
        if not safe_state_path(self.root, directory / "placeholder"):
            raise HouseHealError("the house recovery photo folder is not safe to write")
        try:
            ensure_private_dir(directory)
            target = directory / f"{stem}{_safe_extension(source)}"
            if is_link_like(target):
                raise HouseHealError("the house recovery photo path is a symbolic link")
            if not target.is_file():
                temporary = target.with_name(target.name + ".tmp")
                if is_link_like(temporary):
                    raise HouseHealError("the house recovery photo path is a symbolic link")
                temporary.write_bytes(data)
                temporary.replace(target)
        except HouseHealError:
            raise
        except OSError as exc:
            raise HouseHealError(f"the photo copy could not be saved: {exc}") from None
        return {
            "name": _clean(source.name, 160),
            "path": f"{PHOTO_DIRECTORY}/{target.name}",
            "sha256": digest,
            "bytes": len(data),
        }

    def add_swap(
        self,
        incident_id: Any,
        name: Any,
        before_photo: Any,
        after_photo: Any,
        *,
        note: Any = "",
        confirmed: bool = False,
        technician: Any = "",
    ) -> Dict[str, Any]:
        incident = self._find(incident_id)
        swap_name = _clean(name, 160)
        if not swap_name:
            raise HouseHealError("give the swapped part or item a name")
        if not str(before_photo or "").strip() or not str(after_photo or "").strip():
            raise HouseHealError("both a before photo and an after photo are required")
        if str(Path(str(before_photo)).expanduser()) == str(Path(str(after_photo)).expanduser()):
            raise HouseHealError("the before and after photos must be different files")
        swap_id = uuid.uuid4().hex[:10]
        stem = f"{incident['id']}-{swap_id}"
        before = self._copy_photo(before_photo, f"{stem}-before")
        after = self._copy_photo(after_photo, f"{stem}-after")
        if before["sha256"] and before["sha256"] == after["sha256"]:
            raise HouseHealError(
                "the before and after photos have the same contents; use two "
                "different photos taken before and after the swap"
            )
        now = utc_stamp(self.clock)
        photo_verified = bool(confirmed) and bool(before["sha256"]) and bool(after["sha256"])
        swap = {
            "id": swap_id,
            "incident_id": incident["id"],
            "name": swap_name,
            "before": before,
            "after": after,
            "confirmed": bool(confirmed),
            "photo_verified": photo_verified,
            "technician": _clean(technician, 120),
            "note": _clean(note, MAX_NOTE),
            "note_text": (
                PHOTO_NOTE
                if confirmed
                else "Photos are recorded but not confirmed. OffGrid does not analyze photos."
            ),
            "added_at": now,
        }
        incident["swaps"].append(swap)
        incident["swap_required"] = True
        incident["log"].append(
            {
                "at": now,
                "event": "swap_added",
                "detail": f"Swap {swap_name} added. photo_verified={photo_verified}.",
            }
        )
        self._save()
        self._log(
            "action",
            "House swap recorded",
            f"{swap_name} (photo_verified={photo_verified})",
            incident_id=incident["id"],
            swap_id=swap_id,
        )
        return dict(swap)

    def confirm_swap(self, incident_id: Any, swap_id: Any) -> Dict[str, Any]:
        incident = self._find(incident_id)
        ident = _clean(swap_id, 64)
        swap = next((item for item in incident["swaps"] if item.get("id") == ident), None)
        if swap is None:
            raise HouseHealError(f"No swap with id {ident!r} is saved for this incident")
        if not swap["before"].get("sha256") or not swap["after"].get("sha256"):
            raise HouseHealRefused("Both photos must be copied and hashed before confirming the swap.")
        if swap["before"].get("sha256") == swap["after"].get("sha256"):
            raise HouseHealRefused(
                "The before and after photos have the same contents. Add two different photos."
            )
        swap["confirmed"] = True
        swap["photo_verified"] = True
        swap["note_text"] = PHOTO_NOTE
        swap["confirmed_at"] = utc_stamp(self.clock)
        incident["log"].append(
            {
                "at": utc_stamp(self.clock),
                "event": "swap_confirmed",
                "detail": f"Owner confirmed the after photo for {swap['name']}. Not a safety judgment.",
            }
        )
        self._save()
        return dict(swap)

    def list_swaps(self, incident_id: Any) -> List[Dict[str, Any]]:
        incident = self._find(incident_id)
        return [dict(item) for item in incident.get("swaps") or []]

    def _swap(self, incident: Mapping[str, Any], swap_id: Any = "") -> Optional[Dict[str, Any]]:
        swaps = list(incident.get("swaps") or [])
        if swap_id:
            ident = _clean(swap_id, 64)
            for item in swaps:
                if item.get("id") == ident:
                    return dict(item)
            raise HouseHealError(f"No swap with id {ident!r} is saved for this incident")
        return dict(swaps[-1]) if swaps else None

    # -- verify ------------------------------------------------------------
    def verify(
        self,
        incident_id: Any,
        *,
        checks_confirmed: bool = False,
        swap_id: Any = "",
        qualified_signoff: Any = "",
        note: Any = "",
    ) -> Dict[str, Any]:
        incident = self._find(incident_id)
        code = incident["id"]
        signoff = _clean(qualified_signoff, 160)
        note_text = _clean(note, MAX_NOTE)
        now = utc_stamp(self.clock)

        def _not_verified(status: str, message: str) -> Dict[str, Any]:
            incident["status"] = status
            incident["verified"] = False
            incident["log"].append(
                {
                    "at": now,
                    "event": "verify_attempt",
                    "detail": f"{status}: {message}",
                }
            )
            self._save()
            return {
                "verified": False,
                "incident_id": code,
                "status": status,
                "message": message,
                "verification_note": VERIFICATION_NOTE,
                "safety": incident["safety"],
                "incident": dict(incident),
            }

        if not checks_confirmed:
            return _not_verified(
                "waiting_for_checks",
                "Complete the owner checks and confirm them before verification. "
                "OffGrid cannot verify the work for you.",
            )

        guide = incident.get("steps") or []
        incomplete = [step for step in guide if not step.get("done")]
        if incomplete:
            return _not_verified(
                "waiting_for_steps",
                f"Complete all guide steps before verification ({len(incomplete)} of "
                f"{len(guide)} still open). Mark each step done with: offgrid house-heal "
                f"step-done --incident {code} --step NUMBER",
            )

        if incident["category"] not in CRITICAL_CATEGORIES and not incident.get("reroute"):
            return _not_verified(
                "waiting_for_reroute",
                "Choose a safe reroute plan before verification, or review the safe "
                "options first: offgrid house-heal reroute --incident "
                f"{code} --option OPTION",
            )

        if incident["category"] in QUALIFIED_CATEGORIES and not signoff:
            return _not_verified(
                "waiting_for_qualified_signoff",
                "This hazard needs a qualified professional sign-off. Add "
                "--qualified-signoff with the name of the electrician, utility or "
                "emergency professional who cleared the work.",
            )

        swap = self._swap(incident, swap_id)
        guide = incident.get("steps") or []
        swap_step = any("swap" in str(step.get("title", "")).lower() for step in guide)
        needs_swap = bool(incident.get("swaps")) or bool(incident.get("swap_required")) or swap_step
        if needs_swap:
            if swap is None:
                return _not_verified(
                    "waiting_for_photo_verified_swap",
                    "Add a before and after photo swap for the replaced part, then "
                    "confirm the after photo shows the new part.",
                )
            if not swap.get("photo_verified"):
                return _not_verified(
                    "waiting_for_photo_verified_swap",
                    "The swap photos are recorded but not photo-verified. Confirm that "
                    "the after photo shows the new part. OffGrid does not analyze photos.",
                )

        incident["status"] = "verified_owner_recorded"
        incident["verified"] = True
        incident["verified_at"] = now
        incident["verification"] = {
            "checks_confirmed": True,
            "swap_id": swap.get("id") if swap else "",
            "qualified_signoff": signoff,
            "note": note_text,
            "verification_note": VERIFICATION_NOTE,
        }
        incident["log"].append(
            {
                "at": now,
                "event": "verified",
                "detail": "Owner-recorded verification complete. Not a safety certification.",
            }
        )
        self._save()
        self._log(
            "decision",
            "House recovery verified by owner",
            f"Incident {code}: {CATEGORY_LABELS[incident['category']]}",
            incident_id=code,
        )
        return {
            "verified": True,
            "incident_id": code,
            "status": incident["status"],
            "message": VERIFICATION_NOTE,
            "verification_note": VERIFICATION_NOTE,
            "verification": dict(incident["verification"]),
            "safety": incident["safety"],
            "incident": dict(incident),
        }

    # -- reads -------------------------------------------------------------
    def show(self, incident_id: Any) -> Dict[str, Any]:
        return dict(self._find(incident_id))

    def list_incidents(self, limit: int = 50) -> List[Dict[str, Any]]:
        try:
            count = max(1, int(limit))
        except (TypeError, ValueError):
            count = 50
        rows = []
        for incident in self._state["incidents"][-count:]:
            rows.append(
                {
                    "id": incident.get("id"),
                    "fault": incident.get("fault"),
                    "category": incident.get("category"),
                    "category_label": incident.get("category_label"),
                    "zone": incident.get("zone"),
                    "detected_at": incident.get("detected_at"),
                    "status": incident.get("status"),
                    "severity": incident.get("severity"),
                    "verified": bool(incident.get("verified")),
                }
            )
        return rows

    def status(self, incident_id: Any = "") -> Dict[str, Any]:
        if str(incident_id or "").strip():
            return self.show(incident_id)
        incidents = self._state["incidents"]
        counts: Dict[str, int] = {}
        for incident in incidents:
            key = str(incident.get("status") or "unknown")
            counts[key] = counts.get(key, 0) + 1
        latest = None
        if incidents:
            row = self.list_incidents(1)
            latest = row[0] if row else None
        return {
            "incident_count": len(incidents),
            "status_counts": counts,
            "latest": latest,
            "limits": LIMITS,
            "note": (
                "OffGrid records and guides only. It never switches, reroutes or repairs "
                "anything and does not certify work as safe."
            ),
            "safety": _category_safety("other"),
        }

    def safety(self, fault_or_incident: Any = "") -> Dict[str, Any]:
        text = _clean(fault_or_incident, 240)
        if text:
            for incident in self._state["incidents"]:
                if incident.get("id") == text:
                    payload = dict(incident["safety"])
                    payload["category"] = incident["category"]
                    payload["incident_id"] = incident["id"]
                    return payload
            category = _classify(text)
            payload = dict(_category_safety(category))
            payload["category"] = category
            payload["category_label"] = CATEGORY_LABELS[category]
            return payload
        return {
            "why": (
                "Home faults can cause fire, carbon monoxide poisoning, electric shock, "
                "water damage, spoiled food or cold and heat illness."
            ),
            "recognize": (
                "Gas smell, carbon monoxide alarm, smoke or burning smell, sparks, "
                "water near electricity, no power, no water or extreme indoor heat or cold."
            ),
            "safe_procedure": (
                "Get to a safe place first. Do not touch damaged wiring or gas lines. "
                "Use generators outdoors at least 20 feet from openings and never plug "
                "one into a wall outlet or house wiring. Call a qualified professional."
            ),
            "stop_and_get_help": (
                "Call local emergency services for gas, carbon monoxide, fire, smoke, "
                "shock, a downed line or a medical emergency."
            ),
            "sources": source_records(list(SOURCE_IDS)),
            "limits": LIMITS,
        }

    def sources(self) -> List[Dict[str, str]]:
        return source_records(list(SOURCE_IDS))

    # -- formatting --------------------------------------------------------
    @staticmethod
    def format_incident(incident: Mapping[str, Any]) -> str:
        lines = [
            f"Incident {incident.get('id', '')}: {incident.get('fault', '')}",
            f"Category: {incident.get('category_label', incident.get('category', ''))}",
            f"Status: {incident.get('status', '')} (severity {incident.get('severity', '')})",
        ]
        if incident.get("zone"):
            lines.append(f"Zone: {incident['zone']}")
        safety = incident.get("safety") or {}
        if safety:
            lines.extend(
                [
                    f"Why: {safety.get('why', '')}",
                    f"Recognize: {safety.get('recognize', '')}",
                    f"Safe procedure: {safety.get('safe_procedure', '')}",
                    f"Stop and get help: {safety.get('stop_and_get_help', '')}",
                ]
            )
            for source in safety.get("sources") or []:
                lines.append(f"Source: {source.get('publisher', '')}, {source.get('title', '')} ({source.get('url', '')})")
        if incident.get("reroute"):
            lines.append(f"Reroute: {incident['reroute'].get('title', '')}")
        steps = incident.get("steps") or []
        if steps:
            lines.append("Steps:")
            for step in steps:
                mark = "x" if step.get("done") else " "
                lines.append(f"  [{mark}] {step.get('number')}. {step.get('title', '')}")
                if step.get("detail"):
                    lines.append(f"      {step.get('detail')}")
        swaps = incident.get("swaps") or []
        if swaps:
            lines.append("Swaps:")
            for swap in swaps:
                state = "photo-verified" if swap.get("photo_verified") else "unverified"
                lines.append(f"  - {swap.get('name', '')} [{swap.get('id', '')}] {state}")
        if incident.get("verification_note"):
            lines.append(str(incident["verification_note"]))
        return "\n".join(lines)

    @staticmethod
    def format_status(data: Mapping[str, Any]) -> str:
        if "fault" in data:
            return HouseHeal.format_incident(data)
        lines = [f"House recovery incidents: {data.get('incident_count', 0)}"]
        latest = data.get("latest")
        if latest:
            lines.append(
                f"Latest: {latest.get('id')} {latest.get('fault')} - {latest.get('status')}"
            )
        lines.append(str(data.get("limits", LIMITS)))
        return "\n".join(lines)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=[
            "detect",
            "reroute",
            "guide",
            "step-done",
            "swap-add",
            "verify",
            "show",
            "list",
            "status",
            "safety",
            "sources",
        ],
        help="detect, reroute, guide, step-done, swap-add, verify, show, list, status, safety or sources",
    )
    parser.add_argument("value", nargs="?", default="", help="fault text, incident id or text")
    parser.add_argument("--incident", default="", help="incident id (defaults to the latest incident)")
    parser.add_argument("--fault", default="", help="fault description for detect")
    parser.add_argument("--zone", default="", help="where the fault is, for example kitchen or garage")
    parser.add_argument("--evidence", default="", help="what you see, smell or hear")
    parser.add_argument("--option", default="", help="safe reroute option")
    parser.add_argument("--step", default=None, help="step number for step-done")
    parser.add_argument("--name", default="", help="swap name")
    parser.add_argument("--before", default="", help="before photo path for swap-add")
    parser.add_argument("--after", default="", help="after photo path for swap-add")
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="swap-add: confirm the after photo shows the new part",
    )
    parser.add_argument(
        "--checks-confirmed",
        dest="checks_confirmed",
        action="store_true",
        help="verify: confirm you completed the owner checks",
    )
    parser.add_argument("--swap-id", dest="swap_id", default="", help="verify: swap id to use")
    parser.add_argument(
        "--qualified-signoff",
        dest="qualified_signoff",
        default="",
        help="verify: name of the qualified professional who cleared the work",
    )
    parser.add_argument("--note", default="", help="short note")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--workspace", default=".", help="workspace folder (default: current folder)")


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def _fail(message: str, as_json: bool) -> None:
    if as_json:
        print(json.dumps({"ok": False, "error": message}, indent=2, sort_keys=True))
    else:
        print(message)


def _incident_ref(house: HouseHeal, args: argparse.Namespace) -> str:
    text = str(getattr(args, "incident", "") or getattr(args, "value", "") or "").strip()
    if text:
        return text
    return house._latest_id()


def handle_cli(args: argparse.Namespace) -> int:
    workspace = Path(getattr(args, "workspace", ".") or ".").expanduser()
    workspace.mkdir(parents=True, exist_ok=True)
    action = getattr(args, "action", "status") or "status"
    as_json = bool(getattr(args, "json", False))
    value = str(getattr(args, "value", "") or "").strip()
    house = HouseHeal(workspace)
    try:
        if action == "detect":
            fault = str(getattr(args, "fault", "") or value).strip()
            if not fault:
                _fail("Give a short fault description with --fault or a value.", as_json)
                return 2
            incident = house.detect(
                fault,
                zone=getattr(args, "zone", ""),
                evidence=getattr(args, "evidence", ""),
                source="owner",
            )
            payload = {"ok": True, "incident": incident, "safety": incident["safety"]}
            payload.update(incident)
            if as_json:
                _print_json(payload)
            else:
                print(house.format_incident(incident))
            return 1 if incident["status"] == "stop_and_get_help" else 0
        if action == "reroute":
            ident = _incident_ref(house, args)
            result = house.reroute(ident, option=getattr(args, "option", ""))
            if as_json:
                _print_json({"ok": True, **result})
            else:
                print(f"Incident {result['incident_id']} - {result['status']}")
                for row in result.get("options") or []:
                    if result.get("chosen") == row.get("option"):
                        print(f"* {row.get('option')}: {row.get('title')}")
                    elif not result.get("chosen"):
                        print(f"  {row.get('option')}: {row.get('title')}")
                if result.get("chosen"):
                    for step in result.get("steps") or []:
                        print(f"  {step.get('number')}. {step.get('title')}")
                print(result.get("note", ""))
            return 0
        if action == "guide":
            ident = _incident_ref(house, args)
            result = house.guide(ident)
            if as_json:
                _print_json({"ok": True, **result})
            else:
                print(f"Incident {result['incident_id']} - {result['category_label']} - {result['status']}")
                for step in result["steps"]:
                    mark = "x" if step.get("done") else " "
                    print(f"[{mark}] {step['number']}. {step['title']}")
                    print(f"    {step['detail']}")
                print("Stop and get help: " + result["stop_and_get_help"])
            return 0
        if action == "step-done":
            ident = _incident_ref(house, args)
            if getattr(args, "step", None) is None:
                _fail("Give a step number with --step.", as_json)
                return 2
            result = house.complete_step(ident, args.step, note=getattr(args, "note", ""))
            if as_json:
                _print_json({"ok": True, **result})
            else:
                print(f"Step recorded for incident {result['incident_id']}.")
                for step in result["steps"]:
                    mark = "x" if step.get("done") else " "
                    print(f"[{mark}] {step['number']}. {step['title']}")
            return 0
        if action == "swap-add":
            ident = _incident_ref(house, args)
            swap = house.add_swap(
                ident,
                getattr(args, "name", ""),
                getattr(args, "before", ""),
                getattr(args, "after", ""),
                confirmed=bool(getattr(args, "confirm", False)),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": bool(swap["photo_verified"]), "swap": swap})
            else:
                state = "photo-verified" if swap["photo_verified"] else "unverified"
                print(f"Swap {swap['name']} [{swap['id']}] recorded: {state}.")
                print(swap["note_text"])
            return 0 if swap["photo_verified"] else 1
        if action == "verify":
            ident = _incident_ref(house, args)
            result = house.verify(
                ident,
                checks_confirmed=bool(getattr(args, "checks_confirmed", False)),
                swap_id=getattr(args, "swap_id", ""),
                qualified_signoff=getattr(args, "qualified_signoff", ""),
                note=getattr(args, "note", ""),
            )
            if as_json:
                _print_json({"ok": bool(result["verified"]), **result})
            elif result["verified"]:
                print(f"Incident {result['incident_id']} status: {result['status']}.")
                print(result["verification_note"])
            else:
                print(f"Not verified yet: {result['status']}.")
                print(result["message"])
            return 0 if result["verified"] else 1
        if action in ("show", "status"):
            if value or getattr(args, "incident", ""):
                ident = _incident_ref(house, args)
                incident = house.show(ident)
                if as_json:
                    _print_json({"ok": True, "incident": incident, **incident})
                else:
                    print(house.format_incident(incident))
            else:
                data = house.status()
                if as_json:
                    _print_json({"ok": True, **data})
                else:
                    print(house.format_status(data))
            return 0
        if action == "list":
            rows = house.list_incidents()
            if as_json:
                _print_json({"ok": True, "incidents": rows})
            elif not rows:
                print("No incidents are saved yet.")
            else:
                for row in rows:
                    print(
                        f"{row['id']}  {row['detected_at']}  {row['category_label']}  "
                        f"{row['status']}  {row['fault']}"
                    )
            return 0
        if action == "safety":
            data = house.safety(value or getattr(args, "fault", ""))
            if as_json:
                _print_json({"ok": True, **data})
            else:
                print("Why: " + str(data.get("why", "")))
                print("Recognize: " + str(data.get("recognize", "")))
                print("Safe procedure: " + str(data.get("safe_procedure", "")))
                print("Stop and get help: " + str(data.get("stop_and_get_help", "")))
                for source in data.get("sources") or []:
                    print(f"Source: {source.get('publisher', '')}, {source.get('title', '')} ({source.get('url', '')})")
            return 0
        if action == "sources":
            rows = house.sources()
            if as_json:
                _print_json({"ok": True, "sources": rows})
            else:
                for row in rows:
                    print(f"- {row['publisher']}, {row['title']} ({row['url']})")
                    print(f"  {row['supports']}")
            return 0
        _fail("Unknown action.", as_json)
        return 2
    except HouseHealRefused as exc:
        _fail(str(exc), as_json)
        return 1
    except (HouseHealError, OSError) as exc:
        _fail(f"House recovery could not finish: {exc}", as_json)
        return 2


__all__ = [
    "HouseHeal",
    "HouseHealError",
    "HouseHealRefused",
    "LIMITS",
    "PHOTO_NOTE",
    "SCHEMA_VERSION",
    "SOURCE_IDS",
    "VERIFICATION_NOTE",
    "add_arguments",
    "handle_cli",
]
