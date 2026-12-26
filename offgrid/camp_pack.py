"""Camp Packs Itself: local packing sequencer, verification, and interlocks.

This gives the next item in a fixed safe order, refuses an item until its
prerequisites are packed, and verifies the load before you leave. It does not
move items, control a vehicle or trailer, or replace the maker's instructions.
It deletes nothing.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from . import safety_cards, wow_common as common

FILENAME = "camp_pack.json"
MODES = ("tent", "rv", "cabin")
WATER_LITERS_PER_PERSON_DAY = 2.0


CampPackError = common.WowError


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"packs": [], "active": None})


def _active(state: Dict[str, Any]) -> Dict[str, Any]:
    active_id = state.get("active")
    for pack in state.get("packs") or []:
        if pack.get("id") == active_id:
            return pack
    raise CampPackError("no camp pack is open. Run: offgrid camp-pack plan \"Trip\" --people 2 --days 3 --mode tent")


def _template(mode: str) -> List[Dict[str, Any]]:
    rows = [
        {"id": "water", "title": "Drinking water", "unit": "liters", "qty": "water", "requires": []},
        {"id": "food", "title": "Food", "unit": "person-days", "qty": "food", "requires": []},
        {"id": "fuel_propane", "title": "Stove fuel canister", "unit": "canister", "qty": 1, "requires": []},
        {"id": "lighter", "title": "Lighter or matches", "unit": "each", "qty": 1, "requires": []},
        {"id": "stove", "title": "Camp stove", "unit": "each", "qty": 1, "requires": ["fuel_propane", "lighter"]},
        {"id": "water_filter", "title": "Water filter or treatment", "unit": "each", "qty": 1, "requires": ["water"]},
        {"id": "batteries", "title": "Spare batteries", "unit": "set", "qty": 1, "requires": []},
        {"id": "co_alarm", "title": "Carbon monoxide alarm", "unit": "each", "qty": 1, "requires": ["batteries"]},
        {"id": "headlamp", "title": "Headlamp", "unit": "each", "qty": "people", "requires": ["batteries"]},
        {"id": "shelter", "title": "Tent or tarp shelter", "unit": "each", "qty": 1, "requires": []},
        {"id": "sleeping_bag", "title": "Sleeping bag", "unit": "each", "qty": "people", "requires": []},
        {"id": "first_aid", "title": "First aid kit", "unit": "each", "qty": 1, "requires": []},
        {"id": "documents", "title": "Trip plan, map, and emergency contacts", "unit": "set", "qty": 1, "requires": []},
        {"id": "tools", "title": "Basic tools and tape", "unit": "each", "qty": 1, "requires": []},
    ]
    if mode in ("rv", "cabin"):
        rows = [row for row in rows if row["id"] not in ("shelter", "sleeping_bag")]
    return rows


def plan(
    workspace: Any,
    name: str,
    *,
    people: Any = 1,
    days: Any = 1,
    mode: str = "tent",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_name = common.clean_text(name, 80, "camp pack name", required=True)
    count = int(common.as_number(people, "people", low=1.0, high=20.0))
    day_count = int(common.as_number(days, "days", low=1.0, high=30.0))
    clean_mode = str(mode or "tent").strip().lower()
    if clean_mode not in MODES:
        raise CampPackError(f"mode must be one of: {', '.join(MODES)}")
    water_liters = round(count * day_count * WATER_LITERS_PER_PERSON_DAY, 1)
    items = []
    for sequence, row in enumerate(_template(clean_mode), 1):
        formula = row["qty"]
        if formula == "water":
            qty = water_liters
        elif formula == "food":
            qty = count * day_count
        elif formula == "people":
            qty = count
        else:
            qty = formula
        items.append(
            {
                "id": row["id"],
                "title": row["title"],
                "qty": qty,
                "unit": row["unit"],
                "sequence": sequence,
                "requires": list(row["requires"]),
                "packed": False,
                "packed_at": None,
            }
        )
    state = _state(workspace)
    packs = state.setdefault("packs", [])
    pack = {
        "id": f"pack-{len(packs) + 1}",
        "name": clean_name,
        "mode": clean_mode,
        "people": count,
        "days": day_count,
        "water_required_liters": water_liters,
        "food_required_person_days": count * day_count,
        "created_at": common.now_iso(now),
        "items": items,
        "status": "IN_PROGRESS",
        "ready_to_leave": False,
        "verification": None,
    }
    packs.append(pack)
    state["active"] = pack["id"]
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Created camp pack {pack['id']} for {clean_name}: {count} people, {day_count} days, {clean_mode} mode, {len(items)} items. Water: {water_liters} L. Start with: offgrid camp-pack next",
        "pack": _summary(pack),
        "items": [{"id": row["id"], "title": row["title"], "qty": row["qty"], "unit": row["unit"], "sequence": row["sequence"]} for row in items],
        "note": "This gives the order and checks only. It does not pack items or control hardware. Keep fuel outside living space and follow the safety cards.",
        "safety": [safety_cards.get_card("propane"), safety_cards.get_card("carbon_monoxide")],
    }


def _summary(pack: Dict[str, Any]) -> Dict[str, Any]:
    items = pack.get("items") or []
    packed = sum(1 for row in items if row.get("packed"))
    return {
        "id": pack["id"],
        "name": pack["name"],
        "mode": pack["mode"],
        "people": pack["people"],
        "days": pack["days"],
        "water_required_liters": pack.get("water_required_liters"),
        "food_required_person_days": pack.get("food_required_person_days"),
        "item_count": len(items),
        "packed_count": packed,
        "ready_to_leave": bool(pack.get("ready_to_leave")),
        "status": pack.get("status"),
    }


def _next_unpacked(pack: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    items = sorted(pack.get("items") or [], key=lambda row: int(row.get("sequence", 0)))
    for row in items:
        if not row.get("packed"):
            return row
    return None


def next_item(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    pack = _active(state)
    row = _next_unpacked(pack)
    if not row:
        return {
            "message": "Every item is marked packed. Run: offgrid camp-pack verify",
            "pack": _summary(pack),
            "next_item": None,
            "note": "Verification still has to pass before you leave.",
        }
    blocked = [dep for dep in row.get("requires") or [] if not _packed_by_id(pack, dep)]
    return {
        "message": f"Next item: {row['title']} ({row['qty']} {row['unit']}), item id {row['id']}, step {row['sequence']} of {len(pack['items'])}.",
        "pack": _summary(pack),
        "next_item": row,
        "blocked_by": blocked,
        "note": "Pack this item, then run: offgrid camp-pack pack " + row["id"],
    }


def _packed_by_id(pack: Dict[str, Any], item_id: str) -> bool:
    for row in pack.get("items") or []:
        if row.get("id") == item_id:
            return bool(row.get("packed"))
    return False


def pack_item(workspace: Any, item_id: str, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    pack = _active(state)
    wanted = str(item_id or "").strip().lower()
    row = None
    for candidate in pack.get("items") or []:
        if candidate.get("id") == wanted:
            row = candidate
            break
    if row is None:
        raise CampPackError(f"unknown item id {item_id!r}. Run: offgrid camp-pack next")
    if row.get("packed"):
        raise CampPackError(f"{row['title']} is already marked packed.")
    missing = [dep for dep in row.get("requires") or [] if not _packed_by_id(pack, dep)]
    if missing:
        raise CampPackError(
            f"interlock: pack {', '.join(missing)} before {row['title']}. The sequence keeps each item safe and ready to use."
        )
    row["packed"] = True
    row["packed_at"] = common.now_iso(now)
    pack["ready_to_leave"] = False
    pack["status"] = "IN_PROGRESS"
    common.save_state(workspace, FILENAME, state)
    upcoming = _next_unpacked(pack)
    return {
        "message": f"Packed {row['title']} ({row['qty']} {row['unit']})."
        + (f" Next: {upcoming['title']} ({upcoming['id']})." if upcoming else " All items are packed. Run: offgrid camp-pack verify"),
        "item": row,
        "pack": _summary(pack),
        "next_item": upcoming,
    }


def verify(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    pack = _active(state)
    items = pack.get("items") or []
    checks: List[Dict[str, Any]] = []

    def add(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    unpacked = [row["id"] for row in items if not row.get("packed")]
    add("all_items_packed", not unpacked, "All items are packed." if not unpacked else "Not packed: " + ", ".join(unpacked))
    broken = [
        row["id"]
        for row in items
        if row.get("packed") and any(not _packed_by_id(pack, dep) for dep in row.get("requires") or [])
    ]
    add("interlocks_ok", not broken, "Every interlock is satisfied." if not broken else "Interlock problem: " + ", ".join(broken))

    by_id = {row["id"]: row for row in items}
    water = by_id.get("water")
    water_ok = bool(water and float(water.get("qty") or 0) >= float(pack.get("water_required_liters") or 0))
    add(
        "water_quantity",
        water_ok,
        f"Water is {water.get('qty') if water else 0} L; need at least {pack.get('water_required_liters')} L for {pack['people']} people for {pack['days']} days.",
    )
    food = by_id.get("food")
    food_ok = bool(food and float(food.get("qty") or 0) >= float(pack.get("food_required_person_days") or 0))
    add(
        "food_quantity",
        food_ok,
        f"Food is {food.get('qty') if food else 0} person-days; need at least {pack.get('food_required_person_days')}.",
    )
    co = by_id.get("co_alarm")
    add("co_alarm", bool(co and co.get("packed")), "Carbon monoxide alarm is packed." if co and co.get("packed") else "Carbon monoxide alarm is not packed.")
    first_aid = by_id.get("first_aid")
    add("first_aid", bool(first_aid and first_aid.get("packed")), "First aid kit is packed." if first_aid and first_aid.get("packed") else "First aid kit is not packed.")
    documents = by_id.get("documents")
    add("documents", bool(documents and documents.get("packed")), "Trip plan and emergency contacts are packed." if documents and documents.get("packed") else "Trip plan and emergency contacts are not packed.")

    ready = all(check["passed"] for check in checks)
    verification = {"at": common.now_iso(now), "ready": ready, "checks": checks}
    pack["verification"] = verification
    pack["ready_to_leave"] = ready
    pack["status"] = "READY_TO_LEAVE" if ready else "NOT_READY"
    common.save_state(workspace, FILENAME, state)
    failed = [check for check in checks if not check["passed"]]
    lines = [f"Camp pack {pack['id']} verification: {'READY TO LEAVE' if ready else 'NOT READY'}"]
    for check in checks:
        lines.append(f"  [{'PASS' if check['passed'] else 'FAIL'}] {check['name']}: {check['detail']}")
    lines.append("This is a local checklist. It does not pack items or control hardware. Follow the safety cards for fuel and carbon monoxide.")
    for card in (safety_cards.get_card("propane"), safety_cards.get_card("carbon_monoxide")):
        lines.extend(safety_cards.format_card(card))
    return {
        "message": f"Camp pack {pack['id']} verification: {'READY TO LEAVE' if ready else 'NOT READY'}",
        "pack": _summary(pack),
        "verification": verification,
        "failed": failed,
        "lines": lines,
        "note": "A local checklist, not a guarantee. Keep fuel out of living space, check the CO alarm, and follow the maker's instructions.",
        "safety": [safety_cards.get_card("propane"), safety_cards.get_card("carbon_monoxide")],
    }


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    packs = state.get("packs") or []
    active = None
    try:
        active = _active(state)
    except CampPackError:
        active = None
    rows = []
    for pack in packs:
        row = _summary(pack)
        row["created_at"] = pack.get("created_at")
        rows.append(row)
    if rows:
        message = (
            f"{len(rows)} camp pack{'s' if len(rows) != 1 else ''} saved. Active pack: {active['id']} ({active.get('status', 'UNKNOWN')})."
            if active
            else f"{len(rows)} camp pack{'s' if len(rows) != 1 else ''} saved; no active pack."
        )
    else:
        message = "No camp pack yet. Run: offgrid camp-pack plan \"Trip\" --people 2 --days 3 --mode tent"
    return {
        "configured": bool(rows),
        "active": active["id"] if active else None,
        "count": len(rows),
        "packs": rows,
        "message": message,
        "note": "Local checklist and sequence only. Nothing is deleted. OffGrid does not pack items or control hardware.",
        "safety": [safety_cards.get_card("propane"), safety_cards.get_card("carbon_monoxide")],
    }
