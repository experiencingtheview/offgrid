"""Vehicle Winterization / Desertization: local seasonal checklists.

Plans are plain checklists from user choices. They do not replace the vehicle
manual, local weather warnings, or a qualified mechanic. The tool uses the
existing vehicle-dwelling and carbon-monoxide safety cards and never controls
or changes the vehicle.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

from . import round10_common as common, safety_cards

FILENAME = "vehicle_seasons.json"
MODES = ("winter", "desert")
VEHICLES = ("car", "van", "rv", "truck", "other")


class VehicleSeasonError(common.Round10Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"plans": {}, "active": None, "next_plan": 1})


def _cards() -> List[Dict[str, Any]]:
    return [safety_cards.get_card("vehicle_dwelling"), safety_cards.get_card("carbon_monoxide")]


def _normalize_mode(mode: Any) -> str:
    key = str(mode or "").strip().lower()
    if key in ("winter", "winterize", "winterization"):
        return "winter"
    if key in ("desert", "desertize", "desertization"):
        return "desert"
    raise VehicleSeasonError("mode must be winter or desert")


def _checklist(mode: str, vehicle_type: str, *, has_water_system: bool, pets: bool, sleeps_inside: bool) -> List[Dict[str, str]]:
    items: List[Dict[str, str]] = []
    if mode == "winter":
        items.extend(
            [
                {"id": "winter_vehicle_check", "title": "Check battery, coolant, tires, and lights", "detail": "Test the battery, check coolant freeze protection, tire tread and pressure, wipers, and all lights. Ask a qualified mechanic if unsure."},
                {"id": "winter_weather_route", "title": "Check the forecast and route", "detail": "Check official local weather and road warnings before travel. Carry a charged phone and tell someone your route."},
                {"id": "winter_kit", "title": "Pack a winter emergency kit", "detail": "Carry warm clothes, blankets, food, water, flashlight, first aid, ice scraper, and traction aid. Keep the fuel or charge level above half when you can."},
            ]
        )
        if has_water_system:
            items.append({"id": "winter_water_system", "title": "Protect the water system from freezing", "detail": "Drain the fresh-water lines and tank, or use only food-safe RV antifreeze. Never put automotive antifreeze in drinking-water lines. Ask a qualified RV technician for your system."})
        if sleeps_inside:
            items.append({"id": "winter_sleep_co", "title": "Keep carbon monoxide out of the sleeping space", "detail": "Never use a fuel-burning heater or generator inside a closed vehicle. Keep a working CO alarm and a vent open as the appliance manual says."})
        if pets:
            items.append({"id": "winter_pets", "title": "Plan for pets in cold weather", "detail": "Keep pets warm and dry. Do not leave pets alone in a cold vehicle. Carry water and a familiar blanket."})
        items.append({"id": "winter_never_idle_inside", "title": "Do not run the engine in a closed space", "detail": "Engine exhaust can kill quickly in a closed garage or snow-blocked vehicle. Clear the tailpipe and get out if you smell exhaust."})
    else:
        items.extend(
            [
                {"id": "desert_cooling", "title": "Check cooling system, tires, battery, and fluids", "detail": "Check coolant, hoses, tires, battery, oil, and air filter. Do not open a hot radiator cap. Ask a qualified mechanic for leaks or overheating."},
                {"id": "desert_water", "title": "Carry more water than you plan to need", "detail": "Pack sealed drinking water for every person and pet. A rough minimum is 4 liters per person per day, and more for heat, delays, or activity. Plan for twice the trip time."},
                {"id": "desert_heat_safety", "title": "Never leave people or pets in a parked vehicle", "detail": "Vehicle heat can become deadly fast. Check the back seat every time. Park in shade and open windows only when it is safe and someone stays with the vehicle."},
                {"id": "desert_sun_kit", "title": "Pack sun, shade, and breakdown gear", "detail": "Carry hat, sunscreen, shade cloth, flashlight, first aid, charged phone, and a reflective sign. Tell someone your route."},
                {"id": "desert_flash_flood", "title": "Check flash-flood and weather warnings", "detail": "Check official forecasts before travel. Do not drive or walk through moving water. Move to higher ground if water rises."},
            ]
        )
        if has_water_system:
            items.append({"id": "desert_water_system", "title": "Protect the water system from heat", "detail": "Keep tanks and lines shaded, check for leaks, and carry extra sealed water. Do not use a hose that has been sitting in hot sun for drinking water."})
        if pets:
            items.append({"id": "desert_pets", "title": "Plan for pets in heat", "detail": "Carry water and a bowl. Walk pets on cool ground. Never leave a pet in a parked vehicle, even with windows open."})
        if sleeps_inside:
            items.append({"id": "desert_sleep_heat", "title": "Plan safe air and cooling while sleeping", "detail": "Never run a generator or fuel-burning heater inside. Keep a working CO alarm. Use shade, cross-ventilation, and battery-powered fans that do not drain safety power."})
    return items


def plan(mode: Any, vehicle_type: Any, *, has_water_system: bool = False, pets: bool = False, sleeps_inside: bool = False) -> Dict[str, Any]:
    mode_key = _normalize_mode(mode)
    vehicle = str(vehicle_type or "car").strip().lower()
    if vehicle not in VEHICLES:
        raise VehicleSeasonError(f"vehicle type must be one of: {', '.join(VEHICLES)}")
    items = _checklist(mode_key, vehicle, has_water_system=bool(has_water_system), pets=bool(pets), sleeps_inside=bool(sleeps_inside))
    cards = _cards()
    return {
        "mode": mode_key,
        "vehicle_type": vehicle,
        "flags": {"has_water_system": bool(has_water_system), "pets": bool(pets), "sleeps_inside": bool(sleeps_inside)},
        "items": items,
        "safety": cards,
        "note": "This checklist does not replace the vehicle manual or a qualified mechanic. Stop for warning lights, smoke, hot smells, or exhaust smell.",
    }


def start(workspace: Any, mode: Any, vehicle_type: Any, *, has_water_system: bool = False, pets: bool = False, sleeps_inside: bool = False, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    active = state.get("active")
    if active:
        existing = (state.get("plans") or {}).get(active)
        if existing and not existing.get("completed"):
            raise VehicleSeasonError(f"plan {existing['id']} is still open. Finish it before starting another.")
    report = plan(mode, vehicle_type, has_water_system=has_water_system, pets=pets, sleeps_inside=sleeps_inside)
    plan_id = f"season-{int(state.get('next_plan', 1))}"
    state["next_plan"] = int(state.get("next_plan", 1)) + 1
    row = {
        "id": plan_id,
        "mode": report["mode"],
        "vehicle_type": report["vehicle_type"],
        "flags": report["flags"],
        "started_at": common.now_iso(now),
        "completed_at": None,
        "completed": False,
        "items": [dict(item, done=False, done_at=None) for item in report["items"]],
    }
    state.setdefault("plans", {})[plan_id] = row
    state["active"] = plan_id
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"{report['mode'].title()} plan {plan_id} started for a {report['vehicle_type']}: {len(row['items'])} checks.",
        "plan": row,
        "safety": report["safety"],
        "note": report["note"],
    }


def done(workspace: Any, item_id: str, *, note: str = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    plan_id = state.get("active")
    row = (state.get("plans") or {}).get(plan_id) if plan_id else None
    if not row:
        raise VehicleSeasonError("no vehicle season plan is open. Run: offgrid vehicle-seasons start --mode winter --vehicle van")
    key = str(item_id or "").strip().lower()
    item = next((entry for entry in row["items"] if entry["id"] == key), None)
    if not item:
        raise VehicleSeasonError(f"unknown checklist item {item_id!r}; choose one of: {', '.join(entry['id'] for entry in row['items'])}")
    if item["done"]:
        raise VehicleSeasonError(f"item {key} is already done")
    item["done"] = True
    item["done_at"] = common.now_iso(now)
    item["note"] = common.clean_text(note, 300, "note")
    if all(entry["done"] for entry in row["items"]):
        row["completed"] = True
        row["completed_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    remaining = [entry["id"] for entry in row["items"] if not entry["done"]]
    return {
        "message": f"{key} done. {len(remaining)} item(s) left." if remaining else f"Vehicle {row['mode']} plan {plan_id} complete.",
        "item": item,
        "plan": row,
        "remaining": remaining,
        "safety": _cards(),
    }


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    plan_id = state.get("active")
    row = (state.get("plans") or {}).get(plan_id) if plan_id else None
    if not row:
        return {"configured": False, "message": "No vehicle season plan yet. Run: offgrid vehicle-seasons start --mode winter --vehicle van", "plan": None, "safety": _cards()}
    remaining = [entry["id"] for entry in row["items"] if not entry["done"]]
    return {
        "configured": True,
        "plan": row,
        "remaining": remaining,
        "progress": {"done": len(row["items"]) - len(remaining), "total": len(row["items"])},
        "safety": _cards(),
        "note": "A checklist is not a repair. Stop and get qualified help for smoke, exhaust smell, overheating, or damaged systems.",
    }


def format_plan(row: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Vehicle {row['mode'].title()} / {'Desertization' if row['mode'] == 'desert' else 'Winterization'} plan {row.get('id', '(preview)')}",
        f"Vehicle: {row['vehicle_type']}  |  Flags: " + ", ".join(k for k, v in (row.get("flags") or {}).items() if v),
        "Checklist:",
    ]
    for item in row["items"]:
        mark = "DONE" if item.get("done") else "TODO"
        lines.append(f"  [{mark}] {item['id']}: {item['title']}")
        lines.append("      " + item["detail"])
    for card in row.get("safety") or _cards() if isinstance(row.get("safety"), list) else _cards():
        for line in safety_cards.format_card(card):
            lines.append(line)
    return lines


def format_status(report: Mapping[str, Any]) -> List[str]:
    if not report.get("plan"):
        return [str(report.get("message") or "No vehicle season plan yet.")]
    row = dict(report["plan"])
    row["safety"] = report.get("safety") or _cards()
    lines = format_plan(row)
    lines.append(f"Progress: {report['progress']['done']}/{report['progress']['total']} done.")
    if report.get("note"):
        lines.append("Note: " + report["note"])
    return lines
