"""CLI parsers and handlers for the round sixteen household safety follow-ups."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import (
    family_plan,
    pantry_rotation,
    round16_common,
    safety_cards,
    shutoff_map,
    tow_plan,
    wood_heat,
)
from .round16_common import Round16Error


def _workspace(args: Any) -> Path:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser().resolve()
    if not root.is_dir():
        raise Round16Error(f"workspace does not exist: {root}")
    return root


def _print(args: Any, data: Any, lines: List[str]) -> None:
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        for line in lines:
            print(line)


def _fail(label: str, exc: Exception, as_json: bool, code: int = 1) -> int:
    if as_json:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
    else:
        print(f"{label}: {exc}")
    return code


def _as_of(args: Any) -> Optional[datetime]:
    value = str(getattr(args, "as_of", "") or "").strip()
    if not value:
        return None
    return round16_common.parse_datetime(value, "as of")


def _two_values(first: Any, second: Any, positional: List[str]) -> Tuple[str, str]:
    """Fill two ordered fields from flags first, then leftover positionals."""
    queue = list(positional)
    values: List[str] = []
    for supplied in (first, second):
        text = str(supplied or "").strip()
        if not text and queue:
            text = str(queue.pop(0))
        values.append(text)
    return values[0], values[1]


def add_parsers(subparsers: Any, add_common: Any) -> None:
    shut = subparsers.add_parser(
        "shutoff-map", help="Household shutoff map: local gas, electric, and water shutoff locations and printable card"
    )
    shut.add_argument("action", choices=["record", "label", "status", "card"])
    shut.add_argument("args", nargs="*", help="record: SYSTEM [LOCATION]; label: NAME [LOCATION]; card: NEW_FILE")
    shut.add_argument("--system", default="", help="water, electric, or gas")
    shut.add_argument("--location", default="", help="where the shutoff or label is")
    shut.add_argument("--notes", default="", help="short note")
    shut.add_argument("--not-applicable", action="store_true", help="mark a utility as not present")
    shut.add_argument("--name", default="", help="label name")
    shut.add_argument("--output", default="", help="new file path for the printable card (never overwrites)")
    shut.add_argument("--json", action="store_true")
    add_common(shut, include_verify=False)

    family = subparsers.add_parser(
        "family-plan", help="Household emergency communication and reunification plan with explicit consent"
    )
    family.add_argument("action", choices=["start", "member", "contact", "meeting", "checkin", "revoke", "status", "show", "card"])
    family.add_argument("args", nargs="*", help="start: HOUSEHOLD; member/contact: NAME CONTACT; checkin: PLAN; card: NEW_FILE")
    family.add_argument("--name", default="", help="household, member, or out-of-area contact name")
    family.add_argument("--contact", default="", help="phone, text, or other contact method")
    family.add_argument("--role", default="", help="optional member role")
    family.add_argument("--consent", action="store_true", help="explicit consent to enable the local plan")
    family.add_argument("--near-home", default="", help="familiar meeting place near home")
    family.add_argument("--outside-neighborhood", default="", help="meeting place outside the neighborhood")
    family.add_argument("--plan", default="", help="check-in plan text")
    family.add_argument("--output", default="", help="new file path for the printable card (never overwrites)")
    family.add_argument("--as-of", default="", help="optional date or ISO time for status")
    family.add_argument("--json", action="store_true")
    add_common(family, include_verify=False)

    tow = subparsers.add_parser(
        "tow-plan", help="Towing and payload margin planner from ratings you enter; planning only"
    )
    tow.add_argument("action", choices=["check"], nargs="?", default="check")
    tow.add_argument("--vehicle-gvwr", required=True, help="tow vehicle GVWR from the door label")
    tow.add_argument("--vehicle-curb-weight", required=True, help="tow vehicle curb weight, ready to tow")
    tow.add_argument("--max-tow-rating", required=True, help="manufacturer maximum tow rating for this setup")
    tow.add_argument("--max-tongue-rating", required=True, help="maximum tongue or hitch weight rating")
    tow.add_argument("--trailer-weight", required=True, help="loaded trailer weight, including tongue")
    tow.add_argument("--tongue-weight", required=True, help="loaded tongue or hitch weight")
    tow.add_argument("--cargo-weight", default=0, help="people and cargo in the tow vehicle, not counting tongue weight")
    tow.add_argument("--vehicle-gcwr", default="", help="vehicle GCWR from the door label or owner manual")
    tow.add_argument("--trailer-gvwr", default="", help="trailer GVWR from the trailer plate")
    tow.add_argument("--unit", default="lb", help="lb or kg; use the same unit for every weight")
    tow.add_argument("--json", action="store_true")
    add_common(tow, include_verify=False)

    wood = subparsers.add_parser(
        "wood-heat", help="Wood heat and chimney safety planner from your own sweep, alarm, and moisture records"
    )
    wood.add_argument("action", choices=["setup", "sweep", "wood", "status", "checklist"])
    wood.add_argument("args", nargs="*", help="sweep: DATE [BY]")
    wood.add_argument("--appliance", default="", help="wood_stove, fireplace_insert, fireplace, pellet_stove, cook_stove, or other")
    wood.add_argument("--chimney", default="", help="masonry, factory_built, or unknown")
    wood.add_argument("--clearances-confirmed", action="store_true", help="you confirmed manufacturer clearances")
    wood.add_argument("--co-alarm", action="store_true", help="a working carbon monoxide alarm is installed and tested")
    wood.add_argument("--smoke-alarm", action="store_true", help="working smoke alarms are installed and tested")
    wood.add_argument("--notes", default="", help="short note")
    wood.add_argument("--date", default="", help="sweep or inspection date YYYY-MM-DD")
    wood.add_argument("--by", default="", help="who inspected or swept the chimney")
    wood.add_argument("--moisture", default="", help="wood moisture percent from a meter")
    wood.add_argument("--seasoned-months", default="", help="how many months the wood has seasoned")
    wood.add_argument("--measured-on", default="", help="moisture test date YYYY-MM-DD")
    wood.add_argument("--as-of", default="", help="optional date or ISO time for status")
    wood.add_argument("--json", action="store_true")
    add_common(wood, include_verify=False)

    pantry = subparsers.add_parser(
        "pantry-rotation", help="Deep pantry rotation: local shelf-stable food and water inventory with 1 gallon per person/pet/day math"
    )
    pantry.add_argument("action", choices=["household", "add", "use", "status"])
    pantry.add_argument("args", nargs="*", help="household: PEOPLE; add: NAME; use: ITEM_ID")
    pantry.add_argument("--people", default="", help="number of people in the household")
    pantry.add_argument("--pets", default=0, help="number of pets")
    pantry.add_argument("--name", default="", help="item name")
    pantry.add_argument("--category", default="canned", help="canned, dry, water, or other")
    pantry.add_argument("--quantity", default="", help="quantity to add or use")
    pantry.add_argument("--unit", default="", help="unit such as cans, jars, lb, kg, liters, or gallons")
    pantry.add_argument("--best-by", default="", help="best-by date YYYY-MM-DD")
    pantry.add_argument("--location", default="", help="where the item is stored")
    pantry.add_argument("--target", default="", help="optional target quantity for low-stock warnings")
    pantry.add_argument("--as-of", default="", help="optional date or ISO time for status")
    pantry.add_argument("--json", action="store_true")
    add_common(pantry, include_verify=False)


def cmd_shutoff_map(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = list(args.args or [])
        if action == "record":
            system, location = _two_values(args.system, args.location, positional)
            result = shutoff_map.record(root, system, location, notes=args.notes, not_applicable=bool(args.not_applicable))
            _print(args, result, [result["message"]])
            return 0
        if action == "label":
            name, location = _two_values(args.name, args.location, positional)
            result = shutoff_map.add_label(root, name, location, system=args.system or "electric", notes=args.notes)
            _print(args, result, [result["message"]])
            return 0
        if action == "status":
            report = shutoff_map.status(root)
            _print(args, report, shutoff_map.format_status(report))
            return 0
        if action == "card":
            output = args.output or (positional[0] if positional else "")
            result = shutoff_map.write_card(root, output)
            _print(args, result, [result["message"]])
            return 0
    except (Round16Error, shutoff_map.ShutoffError, ValueError) as exc:
        return _fail("Shutoff map", exc, args.json)
    return 2


def cmd_family_plan(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = list(args.args or [])
        if action == "start":
            name = args.name or (positional[0] if positional else "")
            result = family_plan.start(root, name, consent=bool(args.consent))
            _print(args, result, [result["message"]])
            return 0
        if action == "member":
            name, contact = _two_values(args.name, args.contact, positional)
            result = family_plan.add_member(root, name, contact, role=args.role)
            _print(args, result, [result["message"]])
            return 0
        if action == "contact":
            name, contact = _two_values(args.name, args.contact, positional)
            result = family_plan.set_out_of_area(root, name, contact)
            _print(args, result, [result["message"]])
            return 0
        if action == "meeting":
            result = family_plan.set_meeting_places(root, near_home=args.near_home, outside_neighborhood=args.outside_neighborhood)
            lines = [result["message"], f"  Near home: {result['meeting_places']['near_home'] or 'not set'}", f"  Outside neighborhood: {result['meeting_places']['outside_neighborhood'] or 'not set'}"]
            _print(args, result, lines)
            return 0
        if action == "checkin":
            plan = args.plan or " ".join(positional)
            result = family_plan.set_checkin(root, plan)
            _print(args, result, [result["message"]])
            return 0
        if action == "revoke":
            result = family_plan.revoke(root)
            _print(args, result, [result["message"]])
            return 0
        if action == "status":
            report = family_plan.status(root, now=_as_of(args))
            _print(args, report, family_plan.format_status(report))
            return 0
        if action == "show":
            state = family_plan.current(root)
            _print(args, state, family_plan.format_plan(state))
            return 0
        if action == "card":
            output = args.output or (positional[0] if positional else "")
            result = family_plan.write_card(root, output, now=_as_of(args))
            _print(args, result, [result["message"]])
            return 0
    except (Round16Error, family_plan.FamilyPlanError, ValueError) as exc:
        return _fail("Household emergency plan", exc, args.json)
    return 2


def cmd_tow_plan(args: Any) -> int:
    try:
        if args.action != "check":
            raise tow_plan.TowError("tow-plan only has the check action")
        report = tow_plan.check(
            vehicle_gvwr=args.vehicle_gvwr,
            vehicle_curb_weight=args.vehicle_curb_weight,
            max_tow_rating=args.max_tow_rating,
            max_tongue_rating=args.max_tongue_rating,
            trailer_weight=args.trailer_weight,
            tongue_weight=args.tongue_weight,
            cargo_weight=args.cargo_weight,
            vehicle_gcwr=args.vehicle_gcwr,
            trailer_gvwr=args.trailer_gvwr,
            unit=args.unit,
        )
        _print(args, report, tow_plan.format_report(report))
        return 0 if report["verdict"] == "PASS" else 1
    except (Round16Error, tow_plan.TowError, ValueError) as exc:
        return _fail("Tow plan", exc, getattr(args, "json", False))


def cmd_wood_heat(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = list(args.args or [])
        if action == "setup":
            result = wood_heat.setup(
                root,
                appliance=args.appliance,
                chimney=args.chimney,
                clearances_confirmed=bool(args.clearances_confirmed),
                co_alarm=bool(args.co_alarm),
                smoke_alarm=bool(args.smoke_alarm),
                notes=args.notes,
            )
            _print(args, result, [result["message"]])
            return 0
        if action == "sweep":
            on, by = _two_values(args.date, args.by, positional)
            result = wood_heat.sweep(root, on, by, notes=args.notes)
            _print(args, result, [result["message"]])
            return 0
        if action == "wood":
            result = wood_heat.wood(root, moisture=args.moisture, seasoned_months=args.seasoned_months or None, measured_on=args.measured_on or None)
            _print(args, result, [result["message"]])
            return 0
        if action == "status":
            report = wood_heat.status(root, now=_as_of(args))
            _print(args, report, wood_heat.format_status(report))
            return 0
        if action == "checklist":
            report = wood_heat.checklist()
            lines = ["Wood heat seasonal checklist:"] + ["  - " + item for item in report["items"]]
            lines.extend(safety_cards.format_card(report["safety"]))
            _print(args, report, lines)
            return 0
    except (Round16Error, wood_heat.WoodHeatError, ValueError) as exc:
        return _fail("Wood heat", exc, args.json)
    return 2


def cmd_pantry_rotation(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = list(args.args or [])
        if action == "household":
            people = args.people or (positional[0] if positional else "")
            result = pantry_rotation.set_household(root, people, pets=args.pets)
            _print(args, result, [result["message"]])
            return 0
        if action == "add":
            name = args.name or (positional[0] if positional else "")
            result = pantry_rotation.add_item(
                root,
                name,
                category=args.category,
                quantity=args.quantity,
                unit=args.unit,
                best_by=args.best_by,
                location=args.location,
                target=args.target not in (None, "") and args.target or None,
            )
            _print(args, result, [result["message"]])
            return 0
        if action == "use":
            item_id = positional[0] if positional else (args.name or "")
            quantity = args.quantity if args.quantity not in (None, "") else 1
            result = pantry_rotation.use_item(root, item_id, quantity)
            _print(args, result, [result["message"]])
            return 0
        if action == "status":
            report = pantry_rotation.status(root, now=_as_of(args))
            _print(args, report, pantry_rotation.format_status(report))
            return 0
    except (Round16Error, pantry_rotation.PantryError, ValueError) as exc:
        return _fail("Pantry rotation", exc, args.json)
    return 2


HANDLERS: Dict[str, Any] = {
    "shutoff-map": cmd_shutoff_map,
    "family-plan": cmd_family_plan,
    "tow-plan": cmd_tow_plan,
    "wood-heat": cmd_wood_heat,
    "pantry-rotation": cmd_pantry_rotation,
}
