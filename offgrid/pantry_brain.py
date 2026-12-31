"""Pantry Rotation Brain: use-first rotation plan from your local pantry notes.

This is a separate store from the earlier pantry-rotation tool. It ranks what
to use first from best-by dates, opened dates, and stock targets. It does not
certify food safety, count calories or prices, or delete old records.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from . import round4_common as common
from . import safety_cards

FILENAME = "pantry_brain.json"
SCHEMA = "offgrid.pantry-rotation-brain/1"
CATEGORIES = ("food", "water", "other")
WATER_UNITS_TO_GALLONS = {
    "gal": 1.0,
    "gallon": 1.0,
    "gallons": 1.0,
    "qt": 0.25,
    "quart": 0.25,
    "quarts": 0.25,
    "l": 1.0 / 3.78541,
    "liter": 1.0 / 3.78541,
    "liters": 1.0 / 3.78541,
    "litre": 1.0 / 3.78541,
    "litres": 1.0 / 3.78541,
}
PantryBrainError = common.Round4Error


def _empty() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "household": {"people": 0, "pets": 0},
        "items": [],
        "next_item": 1,
        "updated_at": "",
    }


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, _empty)


def set_household(workspace: Any, people: Any, *, pets: Any = 0, now: Optional[datetime] = None) -> Dict[str, Any]:
    adults = common.whole_number(people, "people", low=0, high=50)
    animals = common.whole_number(pets, "pets", low=0, high=50)
    if adults + animals < 1:
        raise PantryBrainError("household needs at least one person or pet for water-day math")
    state = _state(workspace)
    state["household"] = {"people": adults, "pets": animals}
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved household: {adults} person(s) and {animals} pet(s). Water days use 1 gallon per person or pet per day as a planning number, not a full diet plan.",
        "household": dict(state["household"]),
        "safety": safety_cards.get_card("pantry"),
    }


def add_item(
    workspace: Any,
    name: Any,
    quantity: Any,
    unit: Any,
    *,
    category: Any = "food",
    best_by: Any = "",
    target: Any = "",
    opened_on: Any = "",
    notes: Any = "",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    label = common.clean_text(name, 100, "item name", required=True)
    amount = common.as_number(quantity, "quantity", low=0.0, high=100000.0)
    unit_text = common.clean_text(unit, 30, "unit", required=True)
    cat = str(category or "food").strip().lower()
    if cat not in CATEGORIES:
        raise PantryBrainError("category must be one of: " + ", ".join(CATEGORIES))
    best_date = ""
    if best_by not in (None, ""):
        best_date = common.parse_date(best_by, "best-by date").isoformat()
        if common.parse_date(best_date) > common.today(now) + timedelta(days=365 * 30):
            raise PantryBrainError("best-by date is unrealistically far away; check the year")
    target_value: Optional[float] = None
    if target not in (None, ""):
        target_value = common.as_number(target, "target quantity", low=0.0, high=100000.0)
    opened_date = ""
    if opened_on not in (None, ""):
        parsed_opened = common.parse_date(opened_on, "opened date")
        if parsed_opened > common.today(now):
            raise PantryBrainError("opened date cannot be in the future")
        opened_date = parsed_opened.isoformat()
    state = _state(workspace)
    row = {
        "id": f"pantry-{int(state.get('next_item', 1))}",
        "name": label,
        "quantity": amount,
        "unit": unit_text,
        "category": cat,
        "best_by": best_date,
        "target": target_value,
        "opened_on": opened_date,
        "notes": common.clean_text(notes, 400, "notes"),
        "added_at": common.now_iso(now),
    }
    state["next_item"] = int(state.get("next_item", 1)) + 1
    state.setdefault("items", []).append(row)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved pantry item {row['id']}: {amount:g} {unit_text} {label}.",
        "item": row,
        "safety": safety_cards.get_card("pantry"),
    }


def _find(state: Dict[str, Any], item_id: Any) -> Dict[str, Any]:
    key = str(item_id or "").strip().lower()
    if not key:
        raise PantryBrainError("give a pantry item id, for example pantry-1")
    for row in state.get("items") if isinstance(state.get("items"), list) else []:
        if isinstance(row, dict) and str(row.get("id", "")).lower() == key:
            return row
    raise PantryBrainError(f"unknown pantry item id: {item_id}")


def use_item(workspace: Any, item_id: Any, amount: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    row = _find(state, item_id)
    on_hand = common.stored_number(row.get("quantity"))
    if on_hand is None:
        raise PantryBrainError("the stored quantity for this item is not valid. The file was left unchanged; restore or fix the record before using it.")
    used = common.as_number(amount, "amount used", low=0.0, high=100000.0, allow_zero=False)
    if used > on_hand + 0.0005:
        raise PantryBrainError(f"cannot use {used:g}; only {on_hand:g} {row.get('unit', '')} is recorded on hand. The file was left unchanged.")
    row["quantity"] = round(max(0.0, on_hand - used), 3)
    history = row.get("uses") if isinstance(row.get("uses"), list) else []
    history.append({"amount": used, "at": common.now_iso(now)})
    row["uses"] = history
    row["updated_at"] = common.now_iso(now)
    state["updated_at"] = common.now_iso(now)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Used {used:g} {row.get('unit', '')} of {row.get('name', '')}. {row['quantity']:g} remains; the record is kept at zero if used up.",
        "item": dict(row),
        "safety": safety_cards.get_card("pantry"),
    }


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    current = common.today(now)
    household = state.get("household") if isinstance(state.get("household"), dict) else {}
    people = common.stored_number(household.get("people"))
    pets = common.stored_number(household.get("pets"))
    stop: List[str] = []
    cautions: List[str] = []
    if people is None or pets is None or people + pets < 1:
        stop.append("Set the household first: offgrid pantry-brain household PEOPLE --pets PETS")
        people_value = 0.0
        pets_value = 0.0
    else:
        people_value = people
        pets_value = pets
    raw_items = state.get("items") if isinstance(state.get("items"), list) else []
    rows: List[Dict[str, Any]] = []
    invalid: List[str] = []
    expired: List[str] = []
    expiring: List[str] = []
    date_unknown: List[str] = []
    low_stock: List[str] = []
    water_gallons = 0.0
    water_unknown_units: List[str] = []
    for row in raw_items:
        if not isinstance(row, dict):
            invalid.append("A stored pantry row is not an object.")
            continue
        item_id = str(row.get("id") or "unknown")
        quantity = common.stored_number(row.get("quantity"))
        if quantity is None:
            invalid.append(f"{item_id}: stored quantity is not a valid number.")
            continue
        target = None
        if row.get("target") is not None:
            target = common.stored_number(row.get("target"))
            if target is None:
                invalid.append(f"{item_id}: stored target is not a valid number.")
                continue
        category = str(row.get("category") or "food").lower()
        if category not in CATEGORIES:
            invalid.append(f"{item_id}: stored category is not valid.")
            continue
        unit = str(row.get("unit") or "").strip()
        name = str(row.get("name") or item_id)
        best_by = str(row.get("best_by") or "")
        days_left: Optional[int] = None
        if best_by:
            try:
                best_date = common.parse_date(best_by, "best-by date")
                days_left = (best_date - current).days
            except common.Round4Error:
                invalid.append(f"{item_id}: stored best-by date is not valid.")
                continue
        if category == "water":
            factor = WATER_UNITS_TO_GALLONS.get(unit.lower())
            if factor is None:
                water_unknown_units.append(f"{name} uses the unit {unit!r}; record water in gallons or liters")
            else:
                water_gallons += quantity * factor
        if quantity <= 0:
            if target is not None and target > 0:
                low_stock.append(f"{name} is used up; target is {target:g} {unit}")
            continue
        reason = ""
        priority = 3
        if days_left is not None and days_left < 0:
            expired.append(f"{name} is {abs(days_left)} day(s) past best-by; inspect it and discard if unsafe")
            priority = 0
            reason = f"past best-by by {abs(days_left)} day(s); inspect and use safely or discard"
        elif days_left is not None and days_left <= 30:
            expiring.append(f"{name} reaches best-by in {days_left} day(s)")
            priority = 1
            reason = f"best-by in {days_left} day(s)"
        elif days_left is None:
            date_unknown.append(f"{name} has no best-by date; label it when opened")
            priority = 4
            reason = "no best-by date recorded; use oldest opened stock first"
        else:
            priority = 2
            reason = f"best-by in {days_left} day(s)"
        opened = str(row.get("opened_on") or "")
        if opened:
            reason += f"; opened {opened}"
            if days_left is not None and days_left >= 0:
                priority = min(priority, 1 if days_left > 30 else priority)
        if target is not None and quantity <= target:
            low_stock.append(f"{name} is at or below target ({quantity:g} of {target:g} {unit})")
        rows.append(
            {
                "id": item_id,
                "name": name,
                "quantity": quantity,
                "unit": unit,
                "category": category,
                "best_by": best_by,
                "opened_on": opened,
                "days_left": days_left,
                "reason": reason,
                "_priority": priority,
            }
        )
    if invalid:
        stop.extend(invalid)
    if not rows and not invalid:
        stop.append("No pantry items recorded yet. Add food and water with: offgrid pantry-brain add NAME QTY UNIT")
    if expired:
        cautions.extend(expired)
    if expiring:
        cautions.extend(expiring)
    if date_unknown:
        cautions.extend(date_unknown)
    if low_stock:
        cautions.extend(low_stock)
    if water_unknown_units:
        cautions.extend(water_unknown_units)
    if people_value + pets_value > 0:
        water_days = round(water_gallons / (people_value + pets_value), 1)
        if water_days < 3.0:
            stop.append(f"Stored water covers about {water_days:g} day(s) at 1 gallon per person or pet per day, below the 3-day planning line.")
        elif water_days < 14.0:
            cautions.append(f"Stored water covers about {water_days:g} day(s) at 1 gallon per person or pet per day; keep building toward 14 days.")
    else:
        water_days = None
    rows.sort(key=lambda row: (row["_priority"], row["best_by"] or "9999-12-31", row["id"]))
    for row in rows:
        row.pop("_priority", None)
    verdict = "NOT_READY" if stop else ("CAUTION" if cautions else "READY")
    headlines = {
        "READY": "Use the first item on the rotation plan. Rotation records are current.",
        "CAUTION": "Use the first item on the rotation plan and review the flags below.",
        "NOT_READY": "Pantry records need attention before this plan is ready.",
    }
    card = safety_cards.get_card("pantry")
    return {
        "schema": SCHEMA,
        "verdict": verdict,
        "headline": headlines[verdict],
        "household": {"people": int(people_value), "pets": int(pets_value)},
        "item_count": len(rows),
        "counts": {
            "expired": len(expired),
            "expiring_soon": len(expiring),
            "date_unknown": len(date_unknown),
            "low_stock": len(low_stock),
            "invalid_records": len(invalid),
        },
        "water": {
            "gallons": round(water_gallons, 2),
            "days": water_days,
            "assumption": "1 gallon per person or pet per day for drinking and basic hygiene is an emergency planning number, not a full diet plan.",
        },
        "rotation_plan": rows[:10],
        "use_first": rows[0]["id"] if rows else "",
        "expired": expired,
        "expiring_soon": expiring,
        "date_unknown": date_unknown,
        "low_stock": low_stock,
        "stop_reasons": stop,
        "cautions": cautions,
        "safety": card,
        "sources": list(card["sources"]),
        "note": "Separate local store at .offgrid/round4/pantry_brain.json. Use best-by labels and local food-safety rules. Do not eat food from bulging, leaking, or badly smelling cans. No prices, no calorie estimates, no network, and no automatic deletion.",
        "checked_on": current.isoformat(),
    }


def format_status(report: Dict[str, Any]) -> List[str]:
    lines = [
        f"Pantry Rotation Brain: {report['verdict']}",
        "  " + report["headline"],
        f"  Household: {report['household']['people']} person(s), {report['household']['pets']} pet(s)  |  Items: {report['item_count']}  |  Water: {report['water']['gallons']:g} gal",
    ]
    if report["water"].get("days") is not None:
        lines.append(f"  Water covers about {report['water']['days']:g} day(s) at 1 gallon per person or pet per day.")
    lines.append("Rotation plan (use first):")
    plan = report["rotation_plan"]
    if not plan:
        lines.append("  - nothing on the plan")
    for row in plan:
        lines.append(f"  {row['id']} {row['name']}: {row['quantity']:g} {row['unit']} - {row['reason']}")
    if report["stop_reasons"]:
        lines.append("Stop and fix:")
        lines.extend("  - " + item for item in report["stop_reasons"])
    if report["cautions"]:
        lines.append("Review:")
        lines.extend("  - " + item for item in report["cautions"])
    lines.extend(safety_cards.format_card(report["safety"]))
    lines.append("Note: " + report["note"])
    return lines
