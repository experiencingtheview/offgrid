"""Deep pantry rotation: local shelf-stable food and water records.

Quantities and dates come only from your own entries. The tool estimates water
days from a common planning figure, does not estimate calories, uses no prices,
and does not certify food safety or monitor temperatures.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from . import round16_common as common
from . import safety_cards

FILENAME = "pantry_rotation.json"
SCHEMA = "offgrid.pantry-rotation/1"
CATEGORIES = ("canned", "dry", "water", "other")
LITERS_TO_GALLONS = 0.264172052
WATER_UNITS = {
    "l": "liters",
    "liter": "liters",
    "liters": "liters",
    "litre": "liters",
    "litres": "liters",
    "gal": "gallons",
    "gallon": "gallons",
    "gallons": "gallons",
}
ASSUMPTIONS = [
    "Water needs use 1 gallon (about 3.8 liters) per person and per pet per day, a common emergency planning figure. Hot climates, illness, pregnancy, and heavy activity can raise needs.",
    "A 3-day water supply is the minimum planning level; 14 days is a stronger goal.",
    "No calorie or nutrition target is estimated from these records.",
    "Shelf-stable food still needs safe storage, cool and dry, away from fuel and chemicals. Follow package dates and official food-safety guidance.",
    "OffGrid does not certify food safety, monitor temperature, delete items, or send anything.",
]


PantryError = common.Round16Error


def _empty() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "household": {"people": None, "pets": 0},
        "items": [],
        "next_item": 1,
        "updated_at": "",
    }


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def _fmt_qty(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number == int(number):
        return str(int(number))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def set_household(workspace: Any, people: Any, *, pets: Any = 0, now: Optional[datetime] = None) -> Dict[str, Any]:
    count = common.whole_number(people, "people", low=1, high=100)
    pet_count = common.whole_number(pets, "pets", low=0, high=100)
    state = _state(workspace)
    state["household"] = {"people": count, "pets": pet_count}
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Household size saved: {count} person(s), {pet_count} pet(s).", "household": dict(state["household"])}


def _category(value: Any) -> str:
    key = str(value or "canned").strip().lower()
    if key not in CATEGORIES:
        raise PantryError("category must be: " + ", ".join(CATEGORIES))
    return key


def _unit(value: Any, category: str) -> str:
    text = common.clean_text(value, 30, "unit", required=True)
    key = text.lower()
    if category == "water":
        if key not in WATER_UNITS:
            raise PantryError("water unit must be liters or gallons")
        return WATER_UNITS[key]
    return key


def add_item(
    workspace: Any,
    name: Any,
    *,
    category: Any = "canned",
    quantity: Any,
    unit: Any,
    best_by: Any = "",
    location: Any = "",
    target: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    item_name = common.clean_text(name, 100, "item name", required=True)
    cat = _category(category)
    qty = common.as_number(quantity, "quantity", allow_zero=False)
    unit_name = _unit(unit, cat)
    target_qty: Optional[float] = None
    if target not in (None, ""):
        target_qty = common.as_number(target, "target quantity", allow_zero=False)
    date_text = ""
    if best_by not in (None, ""):
        date_text = common.parse_date(best_by, "best-by date").isoformat()
    state = _state(workspace)
    item = {
        "id": f"item-{int(state.get('next_item', 1))}",
        "name": item_name,
        "category": cat,
        "quantity": qty,
        "unit": unit_name,
        "target": target_qty,
        "best_by": date_text,
        "location": common.clean_text(location, 120, "location"),
        "added_at": common.now_iso(now),
        "used_total": 0,
    }
    state["next_item"] = int(state.get("next_item", 1)) + 1
    state.setdefault("items", []).append(item)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {"message": f"Saved {item['id']}: {item['name']} ({_fmt_qty(qty)} {unit_name}). No prices are stored.", "item": item}


def use_item(workspace: Any, item_id: Any, quantity: Any = 1, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    key = str(item_id or "").strip().lower()
    if not key:
        raise PantryError("give an item id, for example item-1")
    used = common.as_number(quantity, "quantity", allow_zero=False)
    state = _state(workspace)
    items = state.get("items") if isinstance(state.get("items"), list) else []
    item = next((row for row in items if isinstance(row, dict) and str(row.get("id", "")).lower() == key), None)
    if item is None:
        raise PantryError(f"unknown pantry item id: {item_id}")
    current = common.as_number(item.get("quantity"), "stored quantity")
    if used > current + 1e-9:
        raise PantryError(f"only {_fmt_qty(current)} {item.get('unit', '')} of {item.get('name', '')} is recorded; refusing to go below zero")
    item["quantity"] = max(0.0, current - used)
    item["used_total"] = float(item.get("used_total") or 0.0) + used
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Used {_fmt_qty(used)} {item.get('unit', '')} of {item.get('name', '')}. Remaining: {_fmt_qty(item['quantity'])} {item.get('unit', '')}. The item record is kept.",
        "item": item,
    }


def _water_gallons(item: Dict[str, Any], qty: float) -> float:
    if str(item.get("category") or "").lower() != "water":
        return 0.0
    unit = str(item.get("unit") or "").lower()
    if unit == "liters":
        return qty * LITERS_TO_GALLONS
    if unit == "gallons":
        return qty
    return 0.0


def _stored_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0.0:
        return None
    return number


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    today = common.today(now)
    household = state.get("household") if isinstance(state.get("household"), dict) else {}
    people = household.get("people")
    try:
        people_count = int(people) if people is not None else None
    except (TypeError, ValueError):
        people_count = None
    if people_count is not None and people_count <= 0:
        people_count = None
    try:
        pet_count = int(household.get("pets") or 0)
    except (TypeError, ValueError):
        pet_count = 0
    pet_count = max(0, pet_count)

    items = [dict(row) for row in (state.get("items") if isinstance(state.get("items"), list) else []) if isinstance(row, dict)]
    parsed_items: List[Tuple[Dict[str, Any], float, Optional[float]]] = []
    invalid_items: List[Dict[str, Any]] = []
    for row in items:
        raw_qty = row.get("quantity", 0)
        qty = _stored_number(raw_qty)
        if qty is None:
            invalid_items.append({"id": str(row.get("id") or ""), "name": str(row.get("name") or ""), "field": "quantity", "value": raw_qty})
            continue
        raw_target = row.get("target")
        target: Optional[float] = None
        if raw_target is not None:
            target = _stored_number(raw_target)
            if target is None:
                invalid_items.append({"id": str(row.get("id") or ""), "name": str(row.get("name") or ""), "field": "target", "value": raw_target})
                continue
        parsed_items.append((row, qty, target))
    stop: List[str] = []
    cautions: List[str] = []
    for bad in invalid_items:
        label = " ".join(part for part in (bad.get("id"), bad.get("name")) if part) or "unnamed item"
        stop.append(f"Stored {bad.get('field', 'quantity')} for {label} is not valid. Fix the local state file before trusting pantry totals.")
    water_total = sum(_water_gallons(row, qty) for row, qty, _ in parsed_items if qty > 0.0)
    if people_count is None:
        stop.append("Set household size with: offgrid pantry-rotation household PEOPLE [--pets N]")
        water_days = None
    else:
        mouths = people_count + pet_count
        water_days = water_total / mouths if mouths > 0 else 0.0
        if water_days < 3.0:
            stop.append(f"Stored water covers {water_days:.1f} day(s), below the 3-day minimum. Add water for {mouths} person(s)/pet(s) at 1 gallon each per day.")
        elif water_days < 14.0:
            cautions.append(f"Stored water covers {water_days:.1f} day(s). A 14-day supply is a stronger goal.")

    positive = [row for row, qty, _ in parsed_items if qty > 0.0]
    food_items = [row for row in positive if str(row.get("category") or "").lower() != "water"]
    expired: List[Dict[str, Any]] = []
    expiring: List[Dict[str, Any]] = []
    missing_dates: List[Dict[str, Any]] = []
    low_stock: List[Dict[str, Any]] = []
    rotation: List[Dict[str, Any]] = []
    for row, qty, target in parsed_items:
        if target is not None and qty < target - 1e-9:
            low_stock.append({"id": row.get("id", ""), "name": row.get("name", ""), "quantity": qty, "target": target, "unit": row.get("unit", "")})
        if qty <= 0.0:
            continue
        date_text = str(row.get("best_by") or "").strip()
        row_state = "date_unknown"
        if date_text:
            try:
                best = common.parse_date(date_text, "best-by")
            except common.Round16Error:
                row_state = "date_unknown"
                missing_dates.append({"id": row.get("id", ""), "name": row.get("name", "")})
            else:
                if best < today:
                    row_state = "expired_check"
                    expired.append({"id": row.get("id", ""), "name": row.get("name", ""), "best_by": date_text})
                elif best <= today + timedelta(days=30):
                    row_state = "expiring_soon"
                    expiring.append({"id": row.get("id", ""), "name": row.get("name", ""), "best_by": date_text})
                else:
                    row_state = "use_first"
        else:
            missing_dates.append({"id": row.get("id", ""), "name": row.get("name", "")})
        rotation.append(
            {
                "id": row.get("id", ""),
                "name": row.get("name", ""),
                "category": row.get("category", ""),
                "quantity": qty,
                "unit": row.get("unit", ""),
                "best_by": date_text,
                "location": row.get("location", ""),
                "rotation_status": row_state,
            }
        )
    rotation.sort(key=lambda row: (row["best_by"] or "9999-12-31", row["id"]))
    if not food_items:
        stop.append("Add at least one shelf-stable food item with: offgrid pantry-rotation add NAME --category canned --quantity N --unit UNIT")
    if expired:
        cautions.append(f"{len(expired)} item(s) are past their best-by date. Check packaging and official food-safety guidance before using; never use damaged, leaking, bulging, or foul-smelling cans.")
    if expiring:
        cautions.append(f"{len(expiring)} item(s) reach their best-by date within 30 days. Rotate them into meals first.")
    if low_stock:
        cautions.append(f"{len(low_stock)} item(s) are below the target quantity you set.")
    if missing_dates:
        cautions.append(f"{len(missing_dates)} item(s) have no best-by date recorded. Label them and rotate the oldest first.")

    verdict = "NOT_READY" if stop else ("CAUTION" if cautions else "READY")
    headlines = {
        "READY": "Pantry records look ready for rotation. Recheck dates and storage conditions in person.",
        "CAUTION": "Pantry records need a few checks before they count as ready.",
        "NOT_READY": "Pantry records are NOT ready yet.",
    }
    card = safety_cards.get_card("pantry")
    return {
        "schema": SCHEMA,
        "verdict": verdict,
        "headline": headlines[verdict],
        "household": {"people": people_count, "pets": pet_count},
        "water_gallons": round(water_total, 2) if people_count is not None else None,
        "water_days": round(water_days, 1) if water_days is not None else None,
        "item_count": len(positive),
        "food_item_count": len(food_items),
        "rotation": rotation,
        "invalid_items": invalid_items,
        "expired": expired,
        "expiring_soon": expiring,
        "low_stock": low_stock,
        "missing_dates": missing_dates,
        "stop_reasons": stop,
        "cautions": cautions,
        "assumptions": list(ASSUMPTIONS),
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Local inventory records only. No prices, no network, no uploads, and no automatic deletion. Check food and water in person and follow local health guidance.",
        "checked_at": common.now_iso(now),
    }


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [f"Pantry rotation: {report['verdict']}", "  " + report["headline"]]
    household = report.get("household") or {}
    lines.append(f"  Household: {household.get('people') if household.get('people') is not None else 'not set'} person(s), {household.get('pets', 0)} pet(s)")
    if report.get("water_days") is not None:
        lines.append(f"  Stored water: {report.get('water_gallons')} gallon(s), about {report.get('water_days')} day(s) at 1 gallon per person/pet per day")
    lines.append(f"  Items recorded: {report.get('item_count', 0)} ({report.get('food_item_count', 0)} food)")
    if report.get("rotation"):
        lines.append("Use-first order:")
        for row in report["rotation"]:
            label = {
                "expired_check": "CHECK DATE",
                "expiring_soon": "USE SOON",
                "use_first": "USE FIRST",
                "date_unknown": "DATE UNKNOWN",
            }.get(row.get("rotation_status", ""), "IN STOCK")
            lines.append(f"  - [{label}] {row['id']} {row['name']}: {_fmt_qty(row['quantity'])} {row['unit']}" + (f"  best by {row['best_by']}" if row.get("best_by") else "") + (f"  at {row['location']}" if row.get("location") else ""))
    else:
        lines.append("  No items recorded yet.")
    if report["stop_reasons"]:
        lines.append("Stop and fix:")
        lines.extend("  - " + item for item in report["stop_reasons"])
    if report["cautions"]:
        lines.append("Review:")
        lines.extend("  - " + item for item in report["cautions"])
    lines.append("Assumptions:")
    lines.extend("  - " + item for item in report["assumptions"])
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines
