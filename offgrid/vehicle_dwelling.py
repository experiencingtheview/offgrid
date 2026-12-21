"""Vehicle Dwelling Stealth & Safety: CO, ventilation, and legal awareness.

This tool does not help anyone hide from police or property owners. "Stealth"
here means low-profile, lawful, leave-no-trace habits. It gives conservative
flags for fuel-burning appliances, carbon monoxide alarms, ventilation, and
local-rule checks. It is not legal advice.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from . import round14_common as common
from . import safety_cards

FILENAME = "vehicle_dwelling.json"

COOK_FUELS = ("none", "electric", "propane", "butane", "alcohol", "wood", "charcoal", "diesel", "gasoline", "kerosene")
HEAT_FUELS = ("none", "electric", "propane", "butane", "diesel", "kerosene", "wood", "charcoal")
BURNING = {"propane", "butane", "alcohol", "wood", "charcoal", "diesel", "gasoline", "kerosene"}
LOCATION_TYPES = ("unknown", "public_land", "private_property", "street", "campground")

cards_for = ("carbon_monoxide", "fuel_storage", "vehicle_dwelling")

LOW_PROFILE_STEPS = [
    "Park only where overnight stays are allowed. Check signs and ask the land manager or owner when unsure.",
    "Do not hide from police, rangers, or property owners. If asked to move, leave calmly.",
    "Keep curtains or shades closed for privacy, keep noise low, and leave no trash or waste behind.",
    "Keep the exit path clear and keep a fire extinguisher and a working CO alarm inside.",
    "Use a legal dump station or public toilet for waste. Never dump waste water on the ground or street.",
]


def assess(
    *,
    vehicle: str = "",
    cook_fuel: str = "none",
    heat_fuel: str = "none",
    windows_sealed: bool = False,
    vent_open: bool = False,
    co_alarm: bool = False,
    engine_running: bool = False,
    location_type: str = "unknown",
    local_rules_checked: bool = False,
    workspace: Any = None,
) -> Dict[str, Any]:
    cook = str(cook_fuel or "none").strip().lower()
    heat = str(heat_fuel or "none").strip().lower()
    location = str(location_type or "unknown").strip().lower()
    if cook not in COOK_FUELS:
        raise common.Round14Error(f"cook fuel must be one of: {', '.join(COOK_FUELS)}")
    if heat not in HEAT_FUELS:
        raise common.Round14Error(f"heat fuel must be one of: {', '.join(HEAT_FUELS)}")
    if location not in LOCATION_TYPES:
        raise common.Round14Error(f"location type must be one of: {', '.join(LOCATION_TYPES)}")

    findings: List[Dict[str, str]] = []

    def add(level: str, topic: str, detail: str, next_step: str) -> None:
        findings.append({"level": level, "topic": topic, "detail": detail, "next_step": next_step})

    if engine_running:
        add(
            "red",
            "engine",
            "An engine running near where you sleep or stay inside can push carbon monoxide into the vehicle.",
            "Shut off the engine. Move to fresh air. Never idle an engine while sleeping or staying inside.",
        )
    if heat in BURNING:
        add(
            "red",
            "heater",
            "Portable fuel-burning heaters and camping heaters must not be used while sleeping in a vehicle.",
            "Do not sleep with a fuel-burning heater inside. Use a safe electric plan or a heater vented outside by a qualified person.",
        )
    if cook in BURNING and (windows_sealed or not vent_open):
        add(
            "red",
            "cooking_ventilation",
            "Fuel-burning cooking in a closed vehicle can build up carbon monoxide and use up safe air.",
            "Do not cook with fuel inside a closed vehicle. Cook outside or use a safe electric method with ventilation.",
        )
    elif cook in BURNING and vent_open and not windows_sealed:
        add(
            "amber",
            "cooking_ventilation",
            "Fuel-burning cooking is only for waking hours with open ventilation.",
            "Cook only while awake, with windows or vents open, and never leave the stove burning while you sleep.",
        )
    if cook in BURNING or heat in BURNING:
        if not co_alarm:
            add(
                "red",
                "co_alarm",
                "No working carbon monoxide alarm is recorded for this vehicle.",
                "Install a battery-powered CO alarm inside the sleeping area before using any fuel-burning appliance.",
            )
        elif windows_sealed and heat not in BURNING and cook not in BURNING:
            add("amber", "ventilation", "The vehicle is sealed with no fresh air path.", "Open a vent or window a little for fresh air while awake.")
    if heat == "electric" or cook == "electric":
        add(
            "amber",
            "electrical_load",
            "Electric cooking or heating draws high current and can overheat a weak circuit or battery.",
            "Use only safe, rated electric appliances and have a qualified person check wiring, fuses, and battery limits.",
        )
    if not co_alarm and not (cook in BURNING or heat in BURNING):
        add(
            "amber",
            "co_alarm",
            "No carbon monoxide alarm is recorded, even if you use electric appliances now.",
            "Install and test a battery-powered CO alarm inside the sleeping area.",
        )

    if not local_rules_checked:
        add(
            "amber",
            "legal_rules",
            "Local rules for overnight stays, occupancy, waste, and fire bans were not confirmed.",
            "Check current local rules with the land manager, council, or local authority before you stay. This is not legal advice.",
        )
    elif location in ("street", "unknown"):
        add(
            "amber",
            "legal_location",
            "The location type is not confirmed as a place where overnight stays are allowed.",
            "Confirm the current rule for this exact place, or move to a legal campground, private land with permission, or allowed public land.",
        )
    else:
        add(
            "green",
            "legal_rules",
            "You recorded that you checked current local rules for this stay.",
            "Re-check rules when signs, seasons, or local orders change. Keep written permission if you stay on private land.",
        )
    if windows_sealed and vent_open:
        add("amber", "ventilation", "The vehicle is marked sealed even though ventilation is marked open.", "Make sure a window, roof vent, or fan is truly open while you cook or stay inside.")

    ranked = {"red": 3, "amber": 2, "green": 1}
    overall = max((ranked[row["level"]] for row in findings), default=1)
    level = {3: "red", 2: "amber", 1: "green"}[overall]
    verdict = {
        "red": "STOP: do not stay or sleep with this setup. Fix every red item first.",
        "amber": "CAUTION: fix the amber items before you stay or sleep.",
        "green": "OK: the recorded answers meet the basic checklist. Check conditions again on site.",
    }[level]
    safety = [safety_cards.get_card(card_id) for card_id in cards_for]
    result: Dict[str, Any] = {
        "schema": "offgrid.vehicle-dwelling/1",
        "vehicle": common.clean_text(vehicle, 80, "vehicle"),
        "answers": {
            "cook_fuel": cook,
            "heat_fuel": heat,
            "windows_sealed": bool(windows_sealed),
            "vent_open": bool(vent_open),
            "co_alarm": bool(co_alarm),
            "engine_running": bool(engine_running),
            "location_type": location,
            "local_rules_checked": bool(local_rules_checked),
        },
        "level": level,
        "verdict": verdict,
        "findings": findings,
        "low_profile_steps": list(LOW_PROFILE_STEPS),
        "disclaimer": "This is general safety and legal-awareness guidance, not legal advice. Local rules differ and can change.",
        "safety_card_ids": list(cards_for),
        "safety": safety,
    }
    if workspace is not None:
        state = common.load_state(workspace, FILENAME, lambda: {"latest": None})
        state["latest"] = result
        common.save_state(workspace, FILENAME, state)
    return result


def checklist() -> List[str]:
    return [
        "Test the battery CO alarm before every trip and every few weeks.",
        "Never sleep with a fuel-burning heater, camp stove, or lantern running inside.",
        "Do not idle or run the engine while sleeping. Exhaust leaks need a qualified mechanic.",
        "Cook outside when using fuel, or use a safe electric appliance with ventilation and awake supervision.",
        "Check current parking, occupancy, waste, and fire-ban rules for each place before you stay.",
        "Do not camp where it is posted. Ask permission on private land and leave no trace.",
        "Keep a fire extinguisher by the exit, keep the exit clear, and know two ways out.",
        "Tell one trusted person your general travel plan when you can. In an emergency call your local emergency number.",
    ]


def status(workspace: Any) -> Dict[str, Any]:
    state = common.load_state(workspace, FILENAME, lambda: {"latest": None})
    latest = state.get("latest")
    if not latest:
        return {"configured": False, "message": "No vehicle safety check saved yet. Run: offgrid vehicle-dwelling assess ...", "checklist": checklist()}
    return {"configured": True, "latest": latest, "checklist": checklist()}


def format_assessment(report: Mapping[str, Any]) -> List[str]:
    lines = [
        "Vehicle Dwelling Stealth & Safety check",
        f"Vehicle: {report.get('vehicle') or 'not named'}",
        f"Level: {str(report['level']).upper()}",
        str(report["verdict"]),
        "Findings:",
    ]
    for row in report["findings"]:
        lines.append(f"  [{row['level'].upper()}] {row['topic']}: {row['detail']}")
        lines.append(f"     Next step: {row['next_step']}")
    lines.append("Low-profile, lawful habits:")
    for step in report["low_profile_steps"]:
        lines.append("  - " + step)
    lines.append(f"Note: {report['disclaimer']}")
    for card in report["safety"]:
        lines.extend(safety_cards.format_card(card))
    return lines


def format_status(report: Mapping[str, Any]) -> List[str]:
    if not report.get("configured"):
        return [str(report["message"])]
    return format_assessment(report["latest"]) + ["", "Checklist:"] + ["  - " + item for item in report["checklist"]]
