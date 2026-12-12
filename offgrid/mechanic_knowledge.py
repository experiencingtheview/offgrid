"""Verified mechanic knowledge for OffGrid's reviewed memory.

This module does not change model weights.  It turns a small, cited set of
manufacturer and government safety facts into pending lessons.  A human
reviews and accepts the lessons in Training before they enter model recall.

Only official government pages and manufacturer manual lookup pages belong
here.  Keep each fact short, do not copy manual text, and keep the URL next to
the source so a reviewer can check it.
"""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .memory import MemoryStore

VERIFIED_ON = "2026-12-12"
MAX_TEXT = 320


class KnowledgeError(Exception):
    """A knowledge source or lesson is not safe to load."""


@dataclass(frozen=True)
class Source:
    publisher: str
    title: str
    url: str


@dataclass(frozen=True)
class KnowledgeItem:
    slug: str
    text: str
    source: str
    kind: str = "fact"
    confidence: float = 0.9
    tags: Tuple[str, ...] = ()


SOURCES: Dict[str, Source] = {
    "nhtsa_vin": Source(
        "NHTSA",
        "VIN decoder",
        "https://vpic.nhtsa.dot.gov/decoder/",
    ),
    "nhtsa_recalls": Source(
        "NHTSA",
        "Safety recalls",
        "https://www.nhtsa.gov/recalls",
    ),
    "nhtsa_tires": Source(
        "NHTSA",
        "Tire safety",
        "https://www.nhtsa.gov/equipment/tires",
    ),
    "nhtsa_ev": Source(
        "NHTSA",
        "Electric and hybrid vehicle safety",
        "https://www.nhtsa.gov/equipment/electric-and-hybrid-vehicles",
    ),
    "ecfr_brake": Source(
        "eCFR",
        "49 CFR 570.5 service brake system",
        "https://www.ecfr.gov/current/title-49/section-570.5",
    ),
    "cdc_co": Source(
        "CDC",
        "Carbon monoxide poisoning basics",
        "https://www.cdc.gov/carbon-monoxide/about/index.html",
    ),
    "cdc_generator": Source(
        "CDC",
        "Generator safety fact sheet",
        "https://www.cdc.gov/carbon-monoxide/factsheets/generator-safety-fact-sheet.html",
    ),
    "cdc_food": Source(
        "CDC",
        "Keep food safe after a disaster or emergency",
        "https://www.cdc.gov/food-safety/foods/keep-food-safe-after-emergency.html",
    ),
    "cdc_niosh_co": Source(
        "CDC NIOSH",
        "Carbon monoxide hazards at work",
        "https://www.cdc.gov/niosh/carbon-monoxide/about/index.html",
    ),
    "cpsc_generator": Source(
        "CPSC",
        "Portable generator safety alert",
        "https://www.cpsc.gov/s3fs-public/5123_SafetyAlert_PortableGenerators_102021.pdf",
    ),
    "cpsc_dryer": Source(
        "CPSC",
        "Overheated clothes dryers can cause fires",
        "https://www.cpsc.gov/s3fs-public/5022.pdf",
    ),
    "cpsc_recalls": Source(
        "CPSC",
        "Product recalls",
        "https://www.cpsc.gov/Recalls",
    ),
    "osha_loto": Source(
        "OSHA",
        "Control of hazardous energy (lockout/tagout)",
        "https://www.osha.gov/control-hazardous-energy",
    ),
    "osha_electrical": Source(
        "OSHA",
        "Electrical safety",
        "https://www.osha.gov/electrical",
    ),
    "osha_generator": Source(
        "OSHA",
        "Using portable generators safely",
        "https://www.osha.gov/sites/default/files/publications/OSHA3286.pdf",
    ),
    "usfa_electrical": Source(
        "U.S. Fire Administration",
        "Appliance and electrical fire safety",
        "https://www.usfa.fema.gov/prevention/home-fires/prevent-fires/appliance-and-electrical/index.html",
    ),
    "epa_venting": Source(
        "EPA",
        "Prohibition on venting refrigerants",
        "https://www.epa.gov/section608/stationary-refrigeration-prohibition-venting-refrigerants",
    ),
    "epa_608": Source(
        "EPA",
        "Section 608 refrigerant management",
        "https://www.epa.gov/section608",
    ),
    "epa_609": Source(
        "EPA",
        "Motor vehicle air conditioning service requirements",
        "https://www.epa.gov/mvac/regulatory-requirements-mvac-system-servicing",
    ),
    "foodsafety_outage": Source(
        "FoodSafety.gov",
        "Food safety during a power outage",
        "https://www.foodsafety.gov/food-safety-charts/food-safety-during-power-outage",
    ),
    "ford_manuals": Source(
        "Ford",
        "Owner manuals",
        "https://www.ford.com/support/owner-manuals",
    ),
    "toyota_manuals": Source(
        "Toyota",
        "Owner's manuals",
        "https://www.toyota.com/owners/warranty-owners-manuals",
    ),
    "chevrolet_manuals": Source(
        "Chevrolet",
        "Owner manuals",
        "https://www.chevrolet.com/support/vehicle/manuals-guides",
    ),
    "honda_manuals": Source(
        "Honda",
        "Owner's manuals",
        "https://mygarage.honda.com/s/manuals-search?brand=honda",
    ),
    "nissan_manuals": Source(
        "Nissan",
        "Owner manuals",
        "https://www.nissanusa.com/owners/manuals-guides.html",
    ),
    "cummins_manuals": Source(
        "Cummins",
        "Onan RV generator manuals",
        "https://www.cummins.com/generators/rv-generators/rv-generator-manuals",
    ),
    "generac_manuals": Source(
        "Generac",
        "Product manuals",
        "https://www.generac.com/support/product-info-user-manuals",
    ),
    "whirlpool_manuals": Source(
        "Whirlpool",
        "Manuals",
        "https://www.whirlpool.com/services/manuals.html",
    ),
    "ge_manuals": Source(
        "GE Appliances",
        "Manuals",
        "https://www.geappliances.com/ge/service-and-support/literature.htm",
    ),
    "samsung_manuals": Source(
        "Samsung",
        "Manuals",
        "https://www.samsung.com/us/support/downloads",
    ),
    "lg_manuals": Source(
        "LG",
        "Manuals and documents",
        "https://www.lg.com/us/support/manuals",
    ),
}

KNOWLEDGE: List[KnowledgeItem] = [
    KnowledgeItem(
        "vin-format",
        "A VIN has 17 characters and never uses I, O, or Q. Decode the VIN with NHTSA before ordering parts. Confirm the exact model on the door label and in the owner's manual.",
        "nhtsa_vin",
        tags=("vehicle", "vin"),
    ),
    KnowledgeItem(
        "vin-recalls",
        "Check open safety recalls by VIN before a repair. A safety recall repair is usually free at a franchised dealer. Do not ignore a recall because the vehicle seems to run well.",
        "nhtsa_recalls",
        "warning",
        tags=("vehicle", "recall"),
    ),
    KnowledgeItem(
        "tire-pressure",
        "Check tire pressure when the tires are cold, at least 3 hours after driving. Use the door-jamb placard or owner's manual, not the maximum pressure on the tire sidewall. Check the spare too.",
        "nhtsa_tires",
        tags=("vehicle", "tire"),
    ),
    KnowledgeItem(
        "tire-tread",
        "Replace a tire at 2/32 inch tread or sooner if wear is uneven. Inspect sidewalls for cuts, bulges, or cracks each month. Low pressure is a leading cause of tire failure.",
        "nhtsa_tires",
        tags=("vehicle", "tire"),
    ),
    KnowledgeItem(
        "brake-warning",
        "A soft or sinking brake pedal, a red brake warning light, pulling under braking, or metal-on-metal noise means stop driving. Tow the vehicle to a qualified brake technician.",
        "ecfr_brake",
        "warning",
        tags=("vehicle", "brake"),
    ),
    KnowledgeItem(
        "exhaust-carbon-monoxide",
        "Have the exhaust system checked each year. A small exhaust leak can send carbon monoxide into the cabin. If exhaust smells or passengers feel drowsy, open windows and stop in fresh air.",
        "cdc_co",
        "warning",
        tags=("vehicle", "carbon-monoxide"),
    ),
    KnowledgeItem(
        "ev-high-voltage",
        "EV and hybrid high-voltage systems can cause severe shock or death. Only a technician with EV-specific high-voltage training and protective equipment should service orange cables or the battery.",
        "nhtsa_ev",
        "warning",
        tags=("vehicle", "high-voltage"),
    ),
    KnowledgeItem(
        "ev-damage",
        "Treat a damaged or flooded EV or hybrid battery as energized. Do not park it in a garage or within 50 feet of a building. Call emergency services for smoke, fire, hissing, or leaking.",
        "nhtsa_ev",
        "warning",
        tags=("vehicle", "high-voltage"),
    ),
    KnowledgeItem(
        "generator-outdoors",
        "Run a portable generator outdoors only, more than 20 feet from doors, windows, and vents. Point the exhaust away from the building. Never run it in a garage, basement, shed, or crawlspace.",
        "cdc_generator",
        "warning",
        tags=("generator", "carbon-monoxide"),
    ),
    KnowledgeItem(
        "generator-co-alarm",
        "Use a battery-powered or battery-backup carbon monoxide alarm when a generator runs. CO is colorless and odorless. If the alarm sounds or anyone feels dizzy, get to fresh air and call 911.",
        "cdc_co",
        "warning",
        tags=("generator", "carbon-monoxide"),
    ),
    KnowledgeItem(
        "generator-refuel",
        "Turn off a generator and let it cool before refueling. Never refuel a running generator. Store fuel outside living areas in an approved container.",
        "cpsc_generator",
        "warning",
        tags=("generator", "fuel"),
    ),
    KnowledgeItem(
        "generator-backfeed",
        "Never plug a generator into a wall outlet to power house wiring. That is backfeeding and can electrocute utility workers. A qualified electrician must install a transfer switch.",
        "osha_generator",
        "warning",
        tags=("generator", "electrical"),
    ),
    KnowledgeItem(
        "generator-dry",
        "Keep a generator dry and do not touch it with wet hands. Use heavy-duty outdoor cords with all three prongs and no cuts. Keep cords out of water and away from pinch points.",
        "cpsc_generator",
        "warning",
        tags=("generator", "electrical"),
    ),
    KnowledgeItem(
        "generator-no-output",
        "If the engine runs but there is no output, unplug every load first. Reset the generator breaker once only as the manual says, then test one small safe lamp. A repeat trip or no output needs a technician.",
        "generac_manuals",
        tags=("generator", "output"),
    ),
    KnowledgeItem(
        "generator-low-oil",
        "Many generators have a low-oil shutdown. Check oil on a level surface before starting and use the oil type in the manual. Do not bypass a low-oil switch; a repeat shutdown needs service.",
        "cummins_manuals",
        tags=("generator", "oil"),
    ),
    KnowledgeItem(
        "carbon-monoxide-symptoms",
        "CO poisoning symptoms include headache, dizziness, nausea, confusion, fatigue, and loss of consciousness. Get everyone to fresh air and call 911. Do not re-enter until responders say it is safe.",
        "cdc_niosh_co",
        "warning",
        tags=("generator", "carbon-monoxide", "health"),
    ),
    KnowledgeItem(
        "lockout-tagout",
        "Before service, stop the equipment, isolate every energy source, apply a lock and tag, and verify zero energy. Only the person who applied the lock removes it.",
        "osha_loto",
        tags=("electrical", "safety"),
    ),
    KnowledgeItem(
        "test-dead",
        "Treat every wire as live until you test it dead at the exact point of work. Use a tester rated for the voltage. If you cannot prove it is dead, stop.",
        "osha_electrical",
        "warning",
        tags=("electrical", "safety"),
    ),
    KnowledgeItem(
        "panel-qualified",
        "Only a qualified electrician should open a service panel or work on fixed wiring. Do not work alone in a panel. A burning smell, scorch marks, or a hot panel needs immediate help.",
        "osha_electrical",
        "warning",
        tags=("electrical", "panel"),
    ),
    KnowledgeItem(
        "gfci-test",
        "Test a GFCI with its test button and a GFCI tester. If it will not reset or trips again with no load, stop using the circuit and call an electrician. Do not bypass it.",
        "osha_electrical",
        tags=("electrical", "gfci"),
    ),
    KnowledgeItem(
        "cord-damage",
        "Replace a cord with cuts, heat marks, a loose plug, or a missing ground pin. Do not tape over damage. Major appliances should plug directly into a wall outlet, not an extension cord.",
        "usfa_electrical",
        "warning",
        tags=("electrical", "cord"),
    ),
    KnowledgeItem(
        "refrigerant-venting",
        "Do not vent refrigerant. EPA Section 608 prohibits intentional release when servicing or disposing of refrigeration and A/C equipment. Recover refrigerant with certified equipment.",
        "epa_venting",
        "warning",
        tags=("appliance", "refrigerant"),
    ),
    KnowledgeItem(
        "refrigerant-certification",
        "A Section 608-certified technician is required to service equipment where work could release refrigerant. Household refrigerators are small appliances, but recovery rules still apply.",
        "epa_608",
        tags=("appliance", "refrigerant"),
    ),
    KnowledgeItem(
        "vehicle-ac-certification",
        "Vehicle A/C service for payment requires Section 609 certification and approved recovery equipment. Do not vent vehicle refrigerant.",
        "epa_609",
        tags=("vehicle", "refrigerant"),
    ),
    KnowledgeItem(
        "food-temperature",
        "Keep the refrigerator at 40°F (4°C) or below and the freezer at 0°F (-18°C) or below. Discard perishable food above 40°F for more than 2 hours; 1 hour above 90°F.",
        "foodsafety_outage",
        "warning",
        tags=("appliance", "food-safety"),
    ),
    KnowledgeItem(
        "food-outage",
        "With doors closed, a refrigerator keeps food safe up to 4 hours. A full freezer holds 48 hours; a half-full freezer holds 24 hours. When in doubt, throw it out.",
        "cdc_food",
        "warning",
        tags=("appliance", "food-safety"),
    ),
    KnowledgeItem(
        "appliance-unplug",
        "Unplug an appliance before cleaning coils, filters, or panels. Do not touch a wet plug or stand in water. If water is near an outlet or panel, stop and call an electrician.",
        "whirlpool_manuals",
        "warning",
        tags=("appliance", "electrical"),
    ),
    KnowledgeItem(
        "gas-appliance",
        "If you smell gas, do not use a flame or switch. Shut off the gas if safe, ventilate, leave, and call the gas utility or 911. A qualified technician must repair gas piping or burners.",
        "cdc_co",
        "warning",
        tags=("appliance", "gas"),
    ),
    KnowledgeItem(
        "washer-hoses",
        "Check washing machine fill hoses for bulges, cracks, and loose couplings. Shut off the water supply when the machine will be away for a long time. A burst hose can cause major water damage.",
        "whirlpool_manuals",
        tags=("appliance", "water"),
    ),
    KnowledgeItem(
        "dryer-lint",
        "Clean the lint filter before or after each load. Clean the dryer vent and exhaust duct periodically. A blocked vent can overheat and cause a fire.",
        "cpsc_dryer",
        "warning",
        tags=("appliance", "fire"),
    ),
    KnowledgeItem(
        "fridge-coils",
        "Unplug a refrigerator before cleaning condenser coils. Dust and lint on the coils reduce cooling. Do not bend the coils or use a sharp tool. Follow the manual for coil location.",
        "ge_manuals",
        tags=("appliance", "cooling"),
    ),
    KnowledgeItem(
        "appliance-recalls",
        "Check appliances and generators for recalls at CPSC by brand and model. Stop using a recalled product and follow the recall remedy.",
        "cpsc_recalls",
        "warning",
        tags=("appliance", "generator", "recall"),
    ),
    KnowledgeItem(
        "model-serial",
        "Record the model and serial number from the data plate before calling for parts or service. Photograph the plate. The model number is not the same as the brand or the store SKU.",
        "whirlpool_manuals",
        tags=("appliance", "generator", "identity"),
    ),
    KnowledgeItem(
        "drain-filter",
        "Unplug a washer or dishwasher before opening a drain filter. Use a pan and towels. Do not force a stuck cap or open a pump housing; call a technician if water is inside the cabinet.",
        "whirlpool_manuals",
        "warning",
        tags=("appliance", "drain"),
    ),
]


def _check() -> None:
    if len(KNOWLEDGE) < 30:
        raise KnowledgeError("the mechanic knowledge pack is incomplete")
    seen = set()
    for item in KNOWLEDGE:
        if item.slug in seen:
            raise KnowledgeError(f"duplicate knowledge slug: {item.slug}")
        seen.add(item.slug)
        if item.source not in SOURCES:
            raise KnowledgeError(f"unknown source for {item.slug}: {item.source}")
        if not item.text.strip() or len(item.text) > MAX_TEXT:
            raise KnowledgeError(f"lesson text is empty or too long: {item.slug}")
        if not 0.0 <= item.confidence <= 1.0:
            raise KnowledgeError(f"bad confidence for {item.slug}")
        parsed = urllib.parse.urlsplit(SOURCES[item.source].url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise KnowledgeError(f"source is not a secure link: {item.source}")


def source_rows() -> List[Dict[str, str]]:
    _check()
    return [
        {
            "id": key,
            "publisher": source.publisher,
            "title": source.title,
            "url": source.url,
        }
        for key, source in SOURCES.items()
    ]


def lessons() -> List[Dict[str, Any]]:
    """Return stable lesson records ready for MemoryStore."""
    _check()
    return [
        {
            "text": item.text,
            "kind": item.kind,
            "confidence": item.confidence,
            "key": f"mechanic:{item.slug}",
            "source": f"training:mechanic:{item.source}",
            "slug": item.slug,
            "url": SOURCES[item.source].url,
        }
        for item in KNOWLEDGE
    ]


def train(
    memory_path: Path,
    *,
    accept: bool = False,
) -> Dict[str, Any]:
    """Write the verified lessons to memory.

    They stay pending unless the caller explicitly accepts them.  This is the
    review gate used by the rest of OffGrid's training suite.
    """
    _check()
    memory_path = Path(memory_path)
    memory_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        store = MemoryStore(memory_path)
    except Exception as exc:  # noqa: BLE001 - report a usable error
        raise KnowledgeError(f"could not open the lesson store: {exc}") from exc
    stored = 0
    skipped = 0
    try:
        for row in lessons():
            new_id = store.remember(
                row["text"],
                kind=row["kind"],
                confidence=row["confidence"],
                key=row["key"],
                source=row["source"],
                status="accepted" if accept else "pending",
            )
            if new_id is None:
                skipped += 1
            else:
                stored += 1
        pending = [
            item
            for item in store.pending(limit=1000)
            if str(item.source or "").startswith("training:mechanic:")
        ]
    finally:
        store.close()
    return {
        "available": len(KNOWLEDGE),
        "sources": len(SOURCES),
        "stored": stored,
        "skipped": skipped,
        "pending": len(pending),
        "accepted": accept,
        "verified_on": VERIFIED_ON,
        "path": str(memory_path),
    }
