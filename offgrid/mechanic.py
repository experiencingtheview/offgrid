"""Saved equipment and safe first-step diagnostic plans.

The mechanic is deliberately local and conservative.  It keeps a small
equipment registry (vehicle, generator, electrical equipment or appliance)
and turns a symptom into a checklist that starts with safety.  It does not
pretend to be a full service manual: the plan always points back to the
manufacturer's manual for the exact model, and it stops at work that needs a
qualified technician.

The registry lives in ``.offgrid/mechanic.json`` in the workspace.  It contains
model, serial and VIN data, so it is written with the same private-file care as
the other local OffGrid configuration files.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Tuple

REGISTRY_VERSION = 1
REGISTRY_PATH = ".offgrid/mechanic.json"
MAX_EQUIPMENT = 200
MAX_NAME = 80
MAX_FIELD = 120
MAX_NOTES = 2000
MAX_SYMPTOM = 1000
DISCLAIMER = (
    "This is a safe first plan, not the full service manual. Use the manual for "
    "your exact model. A qualified technician should do work that needs a fuel "
    "system, gas line, service panel, high voltage, or sealed refrigerant system."
)

KINDS: Tuple[str, ...] = (
    "vehicle",
    "generator",
    "electrical",
    "appliance",
    "other",
)
KIND_LABELS = {
    "vehicle": "Vehicle",
    "generator": "Generator",
    "electrical": "Electrical",
    "appliance": "Appliance",
    "other": "Other equipment",
}
KIND_ALIASES = {
    "car": "vehicle",
    "truck": "vehicle",
    "van": "vehicle",
    "rv": "vehicle",
    "motorhome": "vehicle",
    "boat": "vehicle",
    "motorcycle": "vehicle",
    "gen": "generator",
    "genny": "generator",
    "genset": "generator",
    "electric": "electrical",
    "electricity": "electrical",
    "wiring": "electrical",
    "outlet": "electrical",
    "breaker": "electrical",
    "washer": "appliance",
    "dryer": "appliance",
    "fridge": "appliance",
    "refrigerator": "appliance",
    "freezer": "appliance",
    "dishwasher": "appliance",
    "oven": "appliance",
    "stove": "appliance",
    "range": "appliance",
    "hvac": "appliance",
    "furnace": "appliance",
    "water_heater": "appliance",
    "tool": "other",
    "pump": "other",
}

# Official places to find the exact manual.  These are lookup pages, not copies
# of manuals; the user keeps the manual for their own model.
MANUAL_SOURCES: Dict[str, List[Dict[str, str]]] = {
    "vehicle": [
        {
            "label": "NHTSA VIN decoder",
            "url": "https://vpic.nhtsa.dot.gov/decoder/",
        },
        {
            "label": "Ford owner manuals",
            "url": "https://www.ford.com/support/owner-manuals",
        },
        {
            "label": "Toyota owner's manuals",
            "url": "https://www.toyota.com/owners/warranty-owners-manuals",
        },
    ],
    "generator": [
        {
            "label": "Cummins Onan RV generator manuals",
            "url": "https://www.cummins.com/generators/rv-generators/rv-generator-manuals",
        },
        {
            "label": "Generac product manuals",
            "url": "https://www.generac.com/support/product-info-user-manuals",
        },
        {
            "label": "CDC generator safety",
            "url": "https://www.cdc.gov/carbon-monoxide/about/index.html",
        },
    ],
    "appliance": [
        {
            "label": "Whirlpool manuals",
            "url": "https://www.whirlpool.com/services/manuals.html",
        },
        {
            "label": "GE Appliances manuals",
            "url": "https://www.geappliances.com/ge/service-and-support/literature.htm",
        },
        {
            "label": "Samsung manuals",
            "url": "https://www.samsung.com/us/support/downloads",
        },
    ],
    "electrical": [
        {
            "label": "OSHA lockout/tagout",
            "url": "https://www.osha.gov/control-hazardous-energy",
        },
        {
            "label": "OSHA electrical safety",
            "url": "https://www.osha.gov/electrical",
        },
    ],
    "other": [],
}

# Brand-specific official manual lookup pages.  A known make narrows the list
# so a Chevrolet owner is not sent to Ford, and an LG owner is not sent to
# Whirlpool.  Unknown makes keep only the generic safety/NHTSA sources.
MANUAL_SOURCES_BY_MAKE: Dict[str, Dict[str, List[Dict[str, str]]]] = {
    "vehicle": {
        "ford": [
            {
                "label": "Ford owner manuals",
                "url": "https://www.ford.com/support/owner-manuals",
            }
        ],
        "toyota": [
            {
                "label": "Toyota owner's manuals",
                "url": "https://www.toyota.com/owners/warranty-owners-manuals",
            }
        ],
        "chevrolet": [
            {
                "label": "Chevrolet owner manuals",
                "url": "https://www.chevrolet.com/support/vehicle/manuals-guides",
            }
        ],
        "gmc": [
            {
                "label": "GMC owner manuals",
                "url": "https://www.gmc.com/support/vehicle/manuals-guides",
            }
        ],
        "buick": [
            {
                "label": "Buick owner manuals",
                "url": "https://www.buick.com/support/vehicle/manuals-and-guides",
            }
        ],
        "cadillac": [
            {
                "label": "Cadillac owner manuals",
                "url": "https://www.cadillac.com/support/vehicle/manuals-guides",
            }
        ],
        "gm": [
            {
                "label": "GM owner manuals",
                "url": "https://experience.gm.com/support/vehicle/manuals-guides",
            }
        ],
        "honda": [
            {
                "label": "Honda owner's manuals",
                "url": "https://mygarage.honda.com/s/manuals-search?brand=honda",
            }
        ],
        "nissan": [
            {
                "label": "Nissan owner manuals",
                "url": "https://www.nissanusa.com/owners/manuals-guides.html",
            }
        ],
    },
    "generator": {
        "generac": [
            {
                "label": "Generac product manuals",
                "url": "https://www.generac.com/support/product-info-user-manuals",
            }
        ],
        "cummins": [
            {
                "label": "Cummins Onan RV generator manuals",
                "url": "https://www.cummins.com/generators/rv-generators/rv-generator-manuals",
            }
        ],
    },
    "appliance": {
        "whirlpool": [
            {
                "label": "Whirlpool manuals",
                "url": "https://www.whirlpool.com/services/manuals.html",
            }
        ],
        "ge": [
            {
                "label": "GE Appliances manuals",
                "url": "https://www.geappliances.com/ge/service-and-support/literature.htm",
            }
        ],
        "samsung": [
            {
                "label": "Samsung manuals",
                "url": "https://www.samsung.com/us/support/downloads",
            }
        ],
        "lg": [
            {
                "label": "LG manuals and documents",
                "url": "https://www.lg.com/us/support/manuals",
            }
        ],
    },
}

MAKE_ALIASES = {
    "chevy": "chevrolet",
    "general motors": "gm",
    "gm": "gm",
    "gmc": "gmc",
    "buick": "buick",
    "cadillac": "cadillac",
    "maytag": "whirlpool",
    "kitchenaid": "whirlpool",
    "amana": "whirlpool",
    "general electric": "ge",
    "cummins": "cummins",
    "onan": "cummins",
}

GENERIC_MANUAL_LABELS = {
    "NHTSA VIN decoder",
    "CDC generator safety",
    "OSHA lockout/tagout",
    "OSHA electrical safety",
}

RECALL_SOURCES = {
    "vehicle": [
        {
            "label": "NHTSA safety recalls",
            "url": "https://www.nhtsa.gov/recalls",
        }
    ],
    "generator": [
        {
            "label": "CPSC product recalls",
            "url": "https://www.cpsc.gov/Recalls",
        }
    ],
    "appliance": [
        {
            "label": "CPSC product recalls",
            "url": "https://www.cpsc.gov/Recalls",
        }
    ],
    "electrical": [
        {
            "label": "CPSC product recalls",
            "url": "https://www.cpsc.gov/Recalls",
        }
    ],
    "other": [
        {
            "label": "CPSC product recalls",
            "url": "https://www.cpsc.gov/Recalls",
        }
    ],
}


def _make_key(make: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", _clean(make, MAX_FIELD).casefold()).strip()
    if not text:
        return ""
    for alias, canonical in MAKE_ALIASES.items():
        if re.search(r"\b" + re.escape(alias) + r"\b", text):
            return canonical
    return text.replace(" ", "")


def _recall_sources(kind: str) -> List[Dict[str, str]]:
    return [dict(item) for item in RECALL_SOURCES.get(kind, [])]


def _manual_sources(kind: str, make: Any = "") -> List[Dict[str, str]]:
    rows = [dict(item) for item in MANUAL_SOURCES.get(kind, [])]
    key = _make_key(make)
    if not key:
        return rows
    specific = [
        dict(item)
        for item in MANUAL_SOURCES_BY_MAKE.get(kind, {}).get(key, [])
    ]
    generic = [item for item in rows if item["label"] in GENERIC_MANUAL_LABELS]
    if specific:
        return specific + generic
    return generic


class MechanicError(Exception):
    """A saved-equipment or diagnostic request that cannot be completed."""


def _clean(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def _kind(value: Any) -> str:
    raw = _clean(value, 40).lower().replace(" ", "_").replace("-", "_")
    raw = KIND_ALIASES.get(raw, raw)
    if raw not in KINDS:
        raise MechanicError(
            "kind must be vehicle, generator, electrical, appliance or other"
        )
    return raw


def _vin(value: Any) -> str:
    text = re.sub(r"\s+", "", str(value or "")).upper()
    if not text:
        return ""
    if len(text) > 17 or not re.fullmatch(r"[A-HJ-NPR-Z0-9]{1,17}", text):
        raise MechanicError(
            "VIN must be up to 17 letters and digits, and cannot contain I, O or Q"
        )
    return text


def _year(value: Any) -> str:
    text = _clean(value, 4)
    if not text:
        return ""
    if not text.isdigit() or not 1886 <= int(text) <= 2100:
        raise MechanicError("year must be a whole number from 1886 to 2100")
    return text


def _manual_url(value: Any) -> str:
    text = _clean(value, 2048)
    if not text:
        return ""
    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise MechanicError("manual must be an http or https link")
    return text


def _id_for(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "equipment"
    candidate = base
    number = 2
    while candidate in taken:
        candidate = f"{base}-{number}"
        number += 1
    return candidate


def _record(row: Any) -> Dict[str, Any]:
    if not isinstance(row, dict):
        raise MechanicError("the equipment file contains an invalid record")
    ident = _clean(row.get("id"), 64)
    name = _clean(row.get("name"), MAX_NAME)
    kind = _kind(row.get("kind"))
    if not ident or not name:
        raise MechanicError("the equipment file contains an incomplete record")
    try:
        created = int(row.get("created") or 0)
        updated = int(row.get("updated") or 0)
    except (TypeError, ValueError) as exc:
        raise MechanicError("the equipment file contains an invalid timestamp") from exc
    return {
        "id": ident,
        "name": name,
        "kind": kind,
        "make": _clean(row.get("make"), MAX_FIELD),
        "model": _clean(row.get("model"), MAX_FIELD),
        "vin": _vin(row.get("vin")),
        "serial": _clean(row.get("serial"), MAX_FIELD),
        "year": _year(row.get("year")),
        "manual": _manual_url(row.get("manual")),
        "notes": _clean(row.get("notes"), MAX_NOTES),
        "created": created,
        "updated": updated,
    }


def manual_sources(kind: str = "", make: Any = "") -> List[Dict[str, str]]:
    if kind:
        return _manual_sources(_kind(kind), make)
    return [
        item
        for name in KINDS
        for item in MANUAL_SOURCES.get(name, [])
    ]


def _vehicle_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Park on level ground. Set the parking brake and chock the wheels.",
            "Do not smoke or work near fuel vapor. If you smell fuel, stop and move away.",
            "Do not touch high-voltage cables, airbags, or brake lines. A qualified technician must service those.",
        ],
        [
            "Bright light and wheel chocks",
            "Digital multimeter (DVOM)",
            "Fuse puller and the fuse map from the owner's manual",
            "OBD-II scanner if the vehicle is 1996 or newer",
        ],
        [
            (
                "Write down the symptom",
                "Note when it happens, any warning lights, recent work, fuel or charge level, and whether the engine cranks.",
            ),
            (
                "Check the 12 V battery",
                "Use a DVOM. A rested lead-acid battery is usually about 12.6 V; below about 12.2 V it needs charging or testing. Check the terminals for tightness and corrosion. Use the vehicle manual for the exact test.",
            ),
            (
                "Check the fuses and relays",
                "Use the fuse map in the owner's manual. Replace only with the same rating. If a fuse blows again, stop and find the short.",
            ),
            (
                "Read the trouble codes",
                "If the vehicle is 1996 or newer, connect an OBD-II scanner and write down every code and freeze-frame value. Do not replace a part because of one code.",
            ),
            (
                "Check the basics",
                "Check fuel level, air intake, oil, coolant, and obvious loose hoses. For a no-crank condition, check the battery, starter relay, and neutral or clutch switch only if the manual names them.",
            ),
            (
                "Use the exact service manual",
                "Follow the diagnostic chart for your year, make, model, and engine. Do not guess torque, fuel pressure, or electrical values.",
            ),
        ],
        [
            "Fire, smoke, or a strong fuel smell",
            "Bare high-voltage cables, damaged battery pack, or airbag damage",
            "Brake or steering damage",
            "Work that needs a lift, a fuel system opening, or high-voltage tools",
        ],
    )


def _generator_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Only run a generator outdoors, more than 20 feet from doors, windows, and vents. Never run it in a garage, basement, crawlspace, or shed.",
            "Use a battery-powered carbon monoxide alarm. If it sounds or you feel dizzy or sick, get to fresh air and call for help.",
            "Let the generator cool before touching it. Do not refuel a running generator.",
            "Do not backfeed a house. A transfer switch must be installed by a qualified electrician.",
        ],
        [
            "Carbon monoxide alarm",
            "Digital multimeter (DVOM)",
            "Owner's or service manual for the exact model",
            "Fuel shutoff tool, oil, spark plug wrench, and air filter as listed in the manual",
        ],
        [
            (
                "Record the model, serial, and error code",
                "Photograph the data plate and the control panel. Write down the exact error code and when it appears.",
            ),
            (
                "Check fuel and fuel valve",
                "Confirm the fuel level and that the correct fuel valve is open. Do not drain or open the fuel system. If you smell fuel, stop.",
            ),
            (
                "Check oil and safety switches",
                "Many generators refuse to start when the oil is low. Check the oil level on a level surface and follow the manual for the low-oil switch.",
            ),
            (
                "Check the battery, air filter, and spark plug",
                "Check the battery voltage and connections. Inspect or replace the air filter only as the manual says. Remove the spark plug only after the engine is cool and the plug boot is removed.",
            ),
            (
                "Separate a start problem from an output problem",
                "If the engine runs but there is no power, turn off all loads and test one small safe load. Do not open the generator's electrical compartment.",
            ),
            (
                "Follow the manual's troubleshooting chart",
                "Use the exact chart for your model. A generator that hunts, surges, smokes, or trips its breaker needs a qualified small-engine or generator technician.",
            ),
        ],
        [
            "Carbon monoxide alarm sounds, or anyone has symptoms",
            "Fuel leak, fire, or smoke",
            "Shock, a hot cord, or a tripped main breaker",
            "A backfeed or transfer-switch question",
        ],
    )


def _electrical_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Treat every wire as live until you test it dead at the exact point of work.",
            "Switch off the breaker, lock the panel, tag it, and verify with a tester. Use lockout/tagout (OSHA 29 CFR 1910.147).",
            "Only a qualified electrician should open a service panel, work on fixed wiring, or touch service entrance cables. Do not work alone in a panel.",
            "Do not bypass a breaker, fuse, GFCI, or ground. Do not use a damaged cord or outlet.",
        ],
        [
            "Non-contact voltage tester and multimeter",
            "GFCI outlet tester",
            "Lockout/tagout kit",
            "Flashlight and insulated gloves",
        ],
        [
            (
                "Name the circuit and the load",
                "Write down which breaker, outlet, cord, or appliance is affected. Note whether the problem follows the appliance or stays with the outlet.",
            ),
            (
                "De-energize and verify",
                "Turn off the breaker, lock and tag it, and test the outlet or wire at the point of work. If you cannot prove it is dead, stop.",
            ),
            (
                "Check the outlet and GFCI",
                "Press the GFCI reset only after the load is unplugged. Test with a GFCI tester. A GFCI that will not reset or trips again needs an electrician.",
            ),
            (
                "Check the cord and plug",
                "Look for cuts, heat marks, a loose plug, or a bent pin. Replace a damaged cord; do not tape over damage.",
            ),
            (
                "Check the appliance on another circuit",
                "Use a safe, known-good outlet. If the appliance trips another circuit, stop using it and read its manual.",
            ),
            (
                "Call for fixed wiring",
                "A hot panel, burning smell, scorched wire, repeated trip, or a circuit that is still live after shutdown needs a qualified electrician.",
            ),
        ],
        [
            "Burning smell, smoke, scorch marks, or a hot panel",
            "Exposed live wires or water near electrical parts",
            "A breaker that trips again after reset",
            "Service entrance, generator transfer switch, or panel work",
        ],
    )


def _appliance_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Unplug the appliance or turn off its dedicated breaker. Pull the plug by the body, not the cord.",
            "For a gas appliance, shut off the gas and ventilate. Do not use a flame or make a spark. A qualified gas technician must repair gas piping or burners.",
            "For a water appliance, shut off the water and remove standing water carefully. Keep electrical parts dry.",
            "Let hot parts cool. Do not open a sealed refrigerant system, a gas valve, or a combustion chamber.",
        ],
        [
            "Owner's manual with the model and serial number",
            "Digital multimeter (DVOM)",
            "Screwdrivers and nut drivers listed in the manual",
            "Flashlight, towels, and a safe container for water",
        ],
        [
            (
                "Record the model, serial, and error code",
                "Photograph the data plate and the control panel. Write down the exact error code and when it appears.",
            ),
            (
                "Check power at the outlet",
                "Unplug the appliance and test the outlet with a known-good lamp or tester. Do not test a live appliance with wet hands.",
            ),
            (
                "Check the cord, plug, and door or lid switch",
                "Look for damage and make sure the door or lid closes fully. Many appliances will not start with a door switch open.",
            ),
            (
                "Check filters, drains, and vents",
                "Clean or replace a filter only as the manual says. Check that a drain hose is not kinked and that a dryer vent is clear.",
            ),
            (
                "Check the manual's error-code table",
                "Follow the exact diagnostic steps for your model. Do not replace a control board or sensor because of one code.",
            ),
            (
                "Know when to call a technician",
                "Gas leaks, sealed refrigerant, burned wiring, a control board, or a repair that needs the appliance moved need a qualified technician.",
            ),
        ],
        [
            "Gas smell, flame, smoke, or scorching",
            "Water touching electrical parts",
            "A sealed refrigerant or combustion system",
            "A repair that needs the appliance moved or the gas line opened",
        ],
    )


def _other_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Stop the equipment and remove its energy source before inspection.",
            "Use the owner's or service manual for the exact model. Do not open a sealed or pressurized part.",
            "Wear the eye, hand, and hearing protection the manual names.",
        ],
        [
            "Owner's or service manual",
            "Digital multimeter (DVOM)",
            "Basic hand tools",
            "Flashlight and personal protective equipment",
        ],
        [
            (
                "Record the model and serial number",
                "Write down the exact symptom, error code, and recent work.",
            ),
            (
                "Check the energy source",
                "Confirm power, fuel, air, or water is present and safe. Then isolate it before inspection.",
            ),
            (
                "Inspect for damage",
                "Look for loose connections, a damaged cord, a blocked vent, a leak, or a broken guard. Do not touch a damaged energized part.",
            ),
            (
                "Use the manual's chart",
                "Follow the manufacturer's diagnostic steps for your model. Do not guess settings or replace parts.",
            ),
        ],
        [
            "Fire, smoke, fuel, gas, or a strong chemical smell",
            "Exposed live wiring or a pressurized part",
            "Damage that could make the equipment fall or start unexpectedly",
        ],
    )


def _vehicle_brake_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Do not drive with a brake fault. A pedal that sinks, a hard pull, smoke, or metal-on-metal grinding needs a tow.",
            "Park on level ground, set the parking brake, and chock the wheels. Brake dust can be harmful; wear gloves and eye protection.",
            "Do not open a brake line, remove a caliper, or jack the vehicle without the manual and safe stands. Brake fluid damages paint and is toxic.",
        ],
        [
            "Flashlight and wheel chocks",
            "Tire pressure gauge",
            "Lug wrench and the owner's manual",
            "Gloves, eye protection, and brake fluid listed in the manual",
        ],
        [
            (
                "Record the brake symptom",
                "Note when the noise or vibration happens, how the pedal feels, any warning lights, tire pressure, and recent brake or tire work.",
            ),
            (
                "Check the brake warning light and fluid level",
                "With the vehicle off and level, read the reservoir against the manual's marks. Do not top off a low reservoir to hide a leak. Low fluid, a red brake light, or an ABS light with a red brake light means stop and get help.",
            ),
            (
                "Check tires and wheels",
                "Check pressure and tread, and look for a loose or damaged wheel. Do not remove a wheel or jack the vehicle unless the manual and safe stands are ready.",
            ),
            (
                "Look at the pads and rotors through the wheel",
                "With the vehicle parked and chocked, use a light to look for thin pads, deep rotor scoring, or rust. Do not remove the caliper or open the hydraulic system. Metal-on-metal means the vehicle should not be driven.",
            ),
            (
                "Do not road-test a brake fault",
                "A grinding, pulling, or soft pedal can fail suddenly. Have the vehicle towed to a qualified brake technician and give them your notes.",
            ),
            (
                "Use the exact service manual",
                "Follow the brake chart, torque values, and fluid specification for your year, make, model, and axle. Do not guess brake specifications.",
            ),
        ],
        [
            "A brake pedal that sinks or feels soft",
            "Metal-on-metal grinding or a wheel that will not turn",
            "The vehicle pulls hard or the steering shakes under braking",
            "Smoke, a fluid leak, or a red brake warning light",
        ],
    )


def _vehicle_overheat_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "If steam or smoke is coming out, stop safely, turn off the engine, and move away. Do not open the radiator cap or a hot hose.",
            "Let the engine cool completely before touching the cooling system. Coolant is toxic and can cause burns.",
            "Do not pour cold water on a hot engine. Do not remove the thermostat or bypass a fan.",
        ],
        [
            "Gloves and eye protection",
            "Flashlight",
            "Owner's manual",
            "Coolant listed in the manual, only after the engine is cool",
        ],
        [
            (
                "Record the overheat event",
                "Note the temperature gauge or warning, steam, coolant loss, recent work, and whether the fan runs. Do not restart a hot engine to test it.",
            ),
            (
                "Let it cool and check the reservoir",
                "Wait until the engine is cool. Read the coolant reservoir against the manual's marks. Do not open the pressurized radiator cap; a shop should pressure-test the system.",
            ),
            (
                "Look for a leak or a bad belt",
                "With the engine off and cool, look for coolant under the vehicle, a split hose, or a loose belt. Do not put your hands near the fan or belts while anything can start.",
            ),
            (
                "Check airflow through the radiator",
                "Look for leaves, a plastic bag, or a blocked grille. Clean only what the manual says is safe; do not bend fins or use high-pressure water.",
            ),
            (
                "Stop if it overheats again",
                "A repeat overheat, coolant loss, a milky oil level, or white exhaust can mean internal damage. Stop and have it towed to a technician.",
            ),
        ],
        [
            "Steam, smoke, or a temperature gauge in the red",
            "Coolant leaking onto the ground or into the engine bay",
            "Milky oil, white exhaust, or a repeat overheat",
            "The engine will not turn off or a belt is flapping loose",
        ],
    )


def _generator_output_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Only run a generator outdoors, more than 20 feet from doors, windows, and vents. Use a battery-powered carbon monoxide alarm.",
            "Turn off and unplug every load before checking output. Do not open the generator's electrical compartment or backfeed a house.",
            "Let the generator cool before touching it. Do not refuel a running generator.",
        ],
        [
            "Carbon monoxide alarm",
            "Digital multimeter (DVOM)",
            "Owner's or service manual for the exact model",
            "One small known-good lamp or safe test load",
        ],
        [
            (
                "Record the output symptom",
                "Note the model, serial, error code, whether the engine runs, and which outlets or circuits are dead.",
            ),
            (
                "Unplug all loads and check the breaker",
                "Turn off every connected load. Find the generator breaker in the manual and reset it once. If it trips again with no load, stop and get a technician.",
            ),
            (
                "Test one small safe load",
                "With the generator running outdoors, test one lamp or small tool in a working outlet. Do not touch damaged cords or wet equipment.",
            ),
            (
                "Check the cord and GFCI",
                "Inspect the cord for heat, cuts, or a loose plug. If the model has a GFCI, test and reset it only as the manual says. Do not open the outlet or generator wiring.",
            ),
            (
                "Follow the output chart in the manual",
                "Use the exact chart for your model. No output with a running engine, a hot cord, or a breaker that trips again needs a qualified generator technician.",
            ),
        ],
        [
            "Carbon monoxide alarm sounds, or anyone has symptoms",
            "A shock, a hot cord, smoke, or a burning smell",
            "A breaker that trips again with no load",
            "A backfeed or transfer-switch question",
        ],
    )


def _appliance_cooling_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Unplug the appliance before cleaning coils or removing a panel. Do not touch electrical parts with wet hands.",
            "Do not open a sealed refrigerant system, a compressor circuit, or a gas line. A qualified technician must do that work.",
            "If food has been above 40°F (4°C) for more than 2 hours, throw it away. When in doubt, throw it out.",
        ],
        [
            "Owner's manual with the model and serial number",
            "Flashlight",
            "Soft brush or vacuum with a brush attachment",
            "Thermometer for the fridge and freezer",
        ],
        [
            (
                "Record the temperature and error code",
                "Note the model, serial, fridge and freezer temperatures, how long it has been warm, and any error code. Do not unplug a fridge just to reset it unless the manual says so.",
            ),
            (
                "Check the door seal and controls",
                "Make sure the door closes fully and the gasket is clean and not torn. Check the temperature setting against the manual. A door left open is a common cause.",
            ),
            (
                "Clean the condenser coils",
                "Unplug the appliance first. Clean lint and dust from the coils and check that air can flow around them. Do not bend the coils or use a sharp tool.",
            ),
            (
                "Check airflow and the error table",
                "Keep vents clear and follow the manual's error-code table. Do not replace a control board or sensor because of one code.",
            ),
            (
                "Know when to call a technician",
                "A warm freezer, a compressor that will not start, a sealed-system leak, or a repeat error needs a qualified appliance technician.",
            ),
        ],
        [
            "A gas smell, smoke, scorching, or a hot plug",
            "Water touching electrical parts",
            "A sealed refrigerant or compressor repair",
            "Food safety is uncertain after a long warm period",
        ],
    )


def _appliance_leak_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Shut off the water supply if the appliance is connected to plumbing. Do not touch electrical parts or a wet plug.",
            "Unplug the appliance only if the plug and your hands are dry and it is safe to reach. If water is near a panel or outlet, stop and call an electrician.",
            "For a gas appliance, shut off the gas and ventilate. Do not use a flame or make a spark.",
        ],
        [
            "Owner's manual with the model and serial number",
            "Towels and a shallow pan",
            "Flashlight",
            "Gloves",
        ],
        [
            (
                "Record where the water appears",
                "Note the model, serial, whether the leak happens during fill, drain, or spin, and any error code.",
            ),
            (
                "Shut off the supply and contain the water",
                "Close the water valve and remove standing water with a towel or pan. Keep water away from outlets, cords, and the appliance control area.",
            ),
            (
                "Check the supply hose and drain hose",
                "Look for a loose connection, a split hose, or a kink. Tighten only a hand-tight connection named in the manual; do not overtighten.",
            ),
            (
                "Check the door seal and visible drain",
                "Clean the gasket and remove lint or debris from the visible drain filter only as the manual says. Do not open a pump housing or sealed part.",
            ),
            (
                "Use the manual and call for internal leaks",
                "A leak from inside the cabinet, a gas smell, or water near electrical parts needs a qualified technician.",
            ),
        ],
        [
            "Water near an outlet, panel, cord, or electrical part",
            "A gas smell or a gas appliance that will not shut off",
            "A leak from inside the appliance cabinet",
            "A hose that cannot be shut off",
        ],
    )


def _appliance_drain_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Unplug the appliance and keep water away from electrical parts. Do not stand in water to reach a plug.",
            "Do not open a pump housing, a sealed refrigerant system, or a gas line. Follow the manual for the filter or drain access.",
            "If the floor is wet near a panel or outlet, stop and call an electrician.",
        ],
        [
            "Owner's manual with the model and serial number",
            "Towels and a shallow pan",
            "Flashlight",
            "Gloves",
        ],
        [
            (
                "Record the drain symptom",
                "Note the model, serial, where the cycle stops, any standing water, and any error code.",
            ),
            (
                "Check the door or lid switch",
                "Make sure the door or lid closes fully. Many appliances will not drain or spin with the switch open.",
            ),
            (
                "Clean the accessible filter",
                "Unplug first. Open only the filter or coin trap the manual names, with a pan and towels ready. Do not force a stuck cap.",
            ),
            (
                "Check the drain hose",
                "Look for a kink, a clogged end, or a hose that is too high. Do not disconnect a hose under pressure.",
            ),
            (
                "Use the error table and call for a pump repair",
                "A pump that does not run, a repeat error, or water inside the cabinet needs a qualified technician.",
            ),
        ],
        [
            "Water near an outlet, panel, or electrical part",
            "A gas smell or a gas appliance",
            "A sealed refrigerant system or a pump repair",
            "A filter cap that will not open without force",
        ],
    )


def _electrical_trip_plan() -> Tuple[List[str], List[str], List[Tuple[str, str]], List[str]]:
    return (
        [
            "Treat every wire as live until you test it dead at the exact point of work. Switch off the breaker, lock the panel, tag it, and verify with a tester.",
            "Only a qualified electrician should open a service panel, work on fixed wiring, or touch service entrance cables. Do not work alone in a panel.",
            "Do not reset a breaker repeatedly, bypass a protective device, or use a damaged cord or outlet.",
        ],
        [
            "Non-contact voltage tester and multimeter",
            "GFCI outlet tester",
            "Lockout/tagout kit",
            "Flashlight and insulated gloves",
        ],
        [
            (
                "Name the circuit and the load",
                "Write down which breaker, outlet, cord, or appliance is affected. Note whether the trip happens with everything unplugged.",
            ),
            (
                "De-energize and verify",
                "Turn off the breaker, lock and tag it, and test at the point of work. If you cannot prove it is dead, stop.",
            ),
            (
                "Unplug the loads and reset once",
                "Unplug every load on the circuit. Reset the breaker once with dry hands. If it trips with no load, stop and call an electrician.",
            ),
            (
                "Test the GFCI and one safe load",
                "Press the GFCI reset only with the load unplugged, then test it. Plug in one known-good lamp. A GFCI that will not reset or trips again needs an electrician.",
            ),
            (
                "Call for fixed wiring or a hot panel",
                "A hot panel, burning smell, scorched wire, shock, or a circuit that is still live after shutdown needs a qualified electrician.",
            ),
        ],
        [
            "Burning smell, smoke, scorch marks, or a hot panel",
            "A shock or exposed live wires",
            "Water near electrical parts",
            "A breaker that trips again after one reset",
        ],
    )


def _symptom_has(text: str, *terms: str) -> bool:
    lowered = text.casefold()
    return any(term in lowered for term in terms)


def _symptom_plan(kind: str, symptom: str) -> Any:
    if kind == "vehicle":
        if _symptom_has(symptom, "brake", "brakes", "grind", "squeal", "squeak", "pedal"):
            return _vehicle_brake_plan
        if _symptom_has(
            symptom,
            "overheat",
            "running hot",
            "gets hot",
            "coolant",
            "temperature",
            "steam",
        ):
            return _vehicle_overheat_plan
    if kind == "generator":
        if _symptom_has(
            symptom,
            "no power",
            "no output",
            "not generating",
            "won't power",
            "wont power",
            "breaker",
            "tripped",
        ):
            return _generator_output_plan
    if kind == "appliance":
        if _symptom_has(
            symptom,
            "not cooling",
            "no cooling",
            "won't cool",
            "wont cool",
            "warm",
            "freezer",
            "refrigerator",
            "fridge",
        ):
            return _appliance_cooling_plan
        if _symptom_has(
            symptom,
            "not draining",
            "won't drain",
            "wont drain",
            "standing water",
            "drain",
        ):
            return _appliance_drain_plan
        if _symptom_has(symptom, "leak", "drip", "puddle", "water"):
            return _appliance_leak_plan
    if kind == "electrical":
        if _symptom_has(
            symptom,
            "breaker",
            "trip",
            "fuse",
            "gfci",
            "outlet",
            "shock",
            "spark",
            "no power",
            "dead",
        ):
            return _electrical_trip_plan
    return None


PLAN_BUILDERS = {
    "vehicle": _vehicle_plan,
    "generator": _generator_plan,
    "electrical": _electrical_plan,
    "appliance": _appliance_plan,
    "other": _other_plan,
}


def format_equipment(item: Dict[str, Any]) -> str:
    details = [KIND_LABELS.get(item["kind"], item["kind"])]
    if item.get("year"):
        details.append(item["year"])
    if item.get("make"):
        details.append(item["make"])
    if item.get("model"):
        details.append("model " + item["model"])
    if item.get("vin"):
        details.append("VIN " + item["vin"])
    if item.get("serial"):
        details.append("serial " + item["serial"])
    lines = [f"{item['name']}  [{item['id']}]", "  " + " · ".join(details)]
    if item.get("manual"):
        lines.append("  manual: " + item["manual"])
    if item.get("notes"):
        lines.append("  notes: " + item["notes"])
    return "\n".join(lines)


def format_plan(plan: Dict[str, Any]) -> str:
    equipment = plan["equipment"]
    lines = [
        "",
        f"{equipment['name']} — {KIND_LABELS.get(equipment['kind'], equipment['kind'])}",
        f"Symptom: {plan['symptom']}",
        "",
        "STOP AND GET HELP IF:",
    ]
    lines.extend("  - " + item for item in plan["stop"])
    lines.extend(["", "SAFETY FIRST:"])
    lines.extend("  - " + item for item in plan["safety"])
    lines.extend(["", "TOOLS:"])
    lines.extend("  - " + item for item in plan["tools"])
    lines.extend(["", "CHECKS:"])
    for index, step in enumerate(plan["steps"], 1):
        lines.append(f"  {index}. {step['title']}")
        lines.append("     " + step["detail"])
    if plan.get("manual"):
        lines.extend(["", "MANUAL: " + plan["manual"]])
    if plan.get("references"):
        lines.extend(["", "OFFICIAL LOOKUPS:"])
        for item in plan["references"]:
            lines.append(f"  - {item['label']}: {item['url']}")
    lines.extend(["", plan.get("disclaimer", DISCLAIMER)])
    return "\n".join(lines)


class Mechanic:
    """Read and write the local equipment registry."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.path = self.root / REGISTRY_PATH
        self._lock = threading.Lock()

    def _read(self) -> Dict[str, Any]:
        if not self.path.is_file():
            return {"version": REGISTRY_VERSION, "equipment": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise MechanicError(f"could not read the equipment file: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("equipment"), list):
            raise MechanicError("the equipment file has an invalid shape")
        rows = [_record(row) for row in data["equipment"]]
        return {"version": REGISTRY_VERSION, "equipment": rows}

    def _write(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        payload = json.dumps(
            {"version": REGISTRY_VERSION, "equipment": data["equipment"]},
            indent=2,
            sort_keys=True,
        ) + "\n"
        descriptor, temporary = tempfile.mkstemp(
            prefix=".mechanic-", suffix=".json", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
            os.replace(temporary, self.path)
        finally:
            try:
                os.unlink(temporary)
            except OSError:
                pass

    def snapshot(self) -> Dict[str, Any]:
        data = self._read()
        return {
            "version": REGISTRY_VERSION,
            "count": len(data["equipment"]),
            "equipment": data["equipment"],
            "kinds": [
                {"id": kind, "label": KIND_LABELS[kind]} for kind in KINDS
            ],
            "path": str(self.path),
        }

    def add(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        name = _clean(payload.get("name"), MAX_NAME)
        if not name:
            raise MechanicError("name is required")
        kind = _kind(payload.get("kind"))
        make = _clean(payload.get("make"), MAX_FIELD)
        model = _clean(payload.get("model"), MAX_FIELD)
        vin = _vin(payload.get("vin"))
        serial = _clean(payload.get("serial"), MAX_FIELD)
        year = _year(payload.get("year"))
        manual = _manual_url(payload.get("manual"))
        notes = _clean(payload.get("notes"), MAX_NOTES)

        with self._lock:
            data = self._read()
            if len(data["equipment"]) >= MAX_EQUIPMENT:
                raise MechanicError(
                    f"the equipment list is full (maximum {MAX_EQUIPMENT})"
                )
            if vin and any(item["vin"] == vin for item in data["equipment"]):
                raise MechanicError("that VIN is already saved")
            taken = {item["id"] for item in data["equipment"]}
            now = int(time.time())
            item = {
                "id": _id_for(name, taken),
                "name": name,
                "kind": kind,
                "make": make,
                "model": model,
                "vin": vin,
                "serial": serial,
                "year": year,
                "manual": manual,
                "notes": notes,
                "created": now,
                "updated": now,
            }
            data["equipment"].append(item)
            self._write(data)
            return item

    def find(self, ident: str) -> Dict[str, Any]:
        needle = _clean(ident, MAX_NAME).casefold()
        if not needle:
            raise MechanicError("equipment id or name is required")
        rows = self._read()["equipment"]
        for item in rows:
            if item["id"].casefold() == needle:
                return item
        matches = [item for item in rows if item["name"].casefold() == needle]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise MechanicError("more than one item has that name; use its id")
        raise MechanicError(f"no saved equipment matches {ident!r}")

    def remove(self, ident: str) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            target = self.find(ident)
            data["equipment"] = [
                item for item in data["equipment"] if item["id"] != target["id"]
            ]
            self._write(data)
            return target

    def diagnose(self, ident: str, symptom: Any = "") -> Dict[str, Any]:
        equipment = self.find(ident)
        text = _clean(symptom, MAX_SYMPTOM) or "general inspection"
        builder = _symptom_plan(equipment["kind"], text) or PLAN_BUILDERS[
            equipment["kind"]
        ]
        safety, tools, steps, stop = builder()
        return {
            "equipment": equipment,
            "symptom": text,
            "safety": safety,
            "tools": tools,
            "steps": [
                {"title": title, "detail": detail} for title, detail in steps
            ],
            "stop": stop,
            "manual": equipment.get("manual") or "",
            "references": _manual_sources(
                equipment["kind"], equipment.get("make")
            )
            + _recall_sources(equipment["kind"]),
            "disclaimer": DISCLAIMER,
        }
