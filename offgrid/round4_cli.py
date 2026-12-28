"""CLI parsers and handlers for the ten round four local-first tools."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import (
    barter_board,
    caregiver_checkin,
    fire_ready_checklist,
    pantry_brain,
    quiet_guardian,
    rig_clearance_scout,
    round4_common,
    salvage_passport,
    safety_cards,
    second_life_battery,
    solar_load_shed,
    water_quality_log,
)
from .round4_common import Round4Error


def _workspace(args: Any) -> Path:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser().resolve()
    if not root.is_dir():
        raise Round4Error(f"workspace does not exist: {root}")
    return root


def _print(args: Any, data: Any, lines: List[str]) -> None:
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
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
    return round4_common.parse_datetime(value, "as of")


def _given(args: Any, flag: str, positional: List[str], index: int) -> str:
    value = str(getattr(args, flag, "") or "").strip()
    if value:
        return value
    if len(positional) > index:
        return str(positional[index]).strip()
    return ""


def _required(value: Any, message: str) -> Any:
    if value is None or str(value).strip() == "":
        raise Round4Error(message)
    return value


def _message_lines(result: Dict[str, Any]) -> List[str]:
    lines = [str(result.get("message") or "")]
    card = result.get("safety")
    if isinstance(card, dict):
        lines.extend(safety_cards.format_card(card))
    return lines


def add_parsers(subparsers: Any, add_common: Any) -> None:
    passport = subparsers.add_parser(
        "salvage-passport", help="Salvage Safety Passport: local safety records for salvaged parts and equipment"
    )
    passport.add_argument("action", choices=["add", "check", "list", "show", "card"], nargs="?", default="list")
    passport.add_argument("args", nargs="*", help="add: NAME; check: ITEM_ID CHECK PASS|FAIL; show/card: ITEM_ID [OUTPUT]")
    passport.add_argument("--name", default="", help="item name for add")
    passport.add_argument("--source", default="", help="where the salvaged item came from")
    passport.add_argument("--use", default="", help="intended use of the item")
    passport.add_argument("--hazards", default="", help="comma list: electrical, fuel, pressure, lifting, rotating, sharp, heat, structural, unknown, none")
    passport.add_argument("--notes", default="", help="short note")
    passport.add_argument("--item", default="", help="item id for check, show, or card")
    passport.add_argument("--check", default="", help="check name: visual, function, safety, insulation, leak, load")
    passport.add_argument("--result", default="", help="pass or fail")
    passport.add_argument("--by", default="", help="who did the check")
    passport.add_argument("--qualified", action="store_true", help="the safety check was done by a qualified person")
    passport.add_argument("--date", default="", help="date the check was done, YYYY-MM-DD")
    passport.add_argument("--output", default="", help="new file path for a passport card")
    passport.add_argument("--json", action="store_true")
    add_common(passport, include_verify=False)

    battery = subparsers.add_parser(
        "second-life-battery", help="Second-Life Battery Grader: conservative grades from your own battery tests"
    )
    battery.add_argument("action", choices=["grade", "history", "show"], nargs="?", default="history")
    battery.add_argument("args", nargs="*", help="grade: LABEL; show: RECORD_ID")
    battery.add_argument("--label", default="", help="short battery label")
    battery.add_argument("--chemistry", default="", help="lead_acid, agm, gel, lifepo4, li_ion, nimh, or other")
    battery.add_argument("--nominal-v", default=None, help="nominal voltage")
    battery.add_argument("--rated-ah", default=None, help="rated capacity in Ah")
    battery.add_argument("--measured-ah", default=None, help="measured capacity in Ah from a capacity test")
    battery.add_argument("--condition", default="good", help="good, worn, swollen, leaking, or damaged")
    battery.add_argument("--rested-v", default=None, help="rested voltage")
    battery.add_argument("--measured-on", default="", help="date tested, YYYY-MM-DD")
    battery.add_argument("--notes", default="", help="short note")
    battery.add_argument("--json", action="store_true")
    add_common(battery, include_verify=False)

    clearance = subparsers.add_parser(
        "rig-clearance", help="Rig Clearance Scout: low-clearance check from your own route records"
    )
    clearance.add_argument("action", choices=["rig", "add", "check", "list"], nargs="?", default="check")
    clearance.add_argument("args", nargs="*", help="add: NAME LOCATION")
    clearance.add_argument("--name", default="", help="obstacle name")
    clearance.add_argument("--location", default="", help="where the obstacle is")
    clearance.add_argument("--height-ft", default=None, help="rig height or posted height limit in feet")
    clearance.add_argument("--width-ft", default=None, help="rig width or posted width limit in feet")
    clearance.add_argument("--weight-lb", default=None, help="rig weight or posted weight limit in pounds")
    clearance.add_argument("--margin-in", default=6, help="safety margin in inches, 0 to 60")
    clearance.add_argument("--source", default="", help="where the limit came from: sign, measured, map, ranger")
    clearance.add_argument("--checked-on", default="", help="date checked, YYYY-MM-DD")
    clearance.add_argument("--notes", default="", help="short note")
    clearance.add_argument("--route", default="", help="only check records whose name or location matches this text")
    clearance.add_argument("--json", action="store_true")
    add_common(clearance, include_verify=False)

    caregiver = subparsers.add_parser(
        "caregiver-checkin", help="Caregiver Check-In: local check-in plan and log with revocable consent"
    )
    caregiver.add_argument("action", choices=["start", "contact", "log", "status", "show", "revoke", "card"], nargs="?", default="status")
    caregiver.add_argument("args", nargs="*", help="start: NAME; contact: NAME METHOD; log: ok|needs_help|no_answer; card: OUTPUT")
    caregiver.add_argument("--name", default="", help="person label for start or contact name")
    caregiver.add_argument("--method", default="", help="contact method for contact")
    caregiver.add_argument("--status", default="", help="check-in status: ok, needs_help, or no_answer")
    caregiver.add_argument("--note", default="", help="short note")
    caregiver.add_argument("--at", default="", help="check-in date or ISO time")
    caregiver.add_argument("--interval-hours", default=24, help="check-in interval in hours, 1 to 168")
    caregiver.add_argument("--window-hours", default=2, help="grace window in hours, 0 to 48")
    caregiver.add_argument("--consent", action="store_true", help="explicit consent to save the plan and notes")
    caregiver.add_argument("--output", default="", help="new file path for a check-in card")
    caregiver.add_argument("--as-of", default="", help="optional date or ISO time for status")
    caregiver.add_argument("--json", action="store_true")
    add_common(caregiver, include_verify=False)

    solar = subparsers.add_parser(
        "solar-shed", help="Solar Load-Shedder: plan-only load priorities and shed order from your numbers"
    )
    solar.add_argument("action", choices=["add", "list", "plan"], nargs="?", default="plan")
    solar.add_argument("args", nargs="*", help="add: NAME")
    solar.add_argument("--name", default="", help="load name")
    solar.add_argument("--watts", default=None, help="load power in watts")
    solar.add_argument("--hours", default=None, help="hours per day, 0.1 to 24")
    solar.add_argument("--priority", default="normal", help="critical, normal, or optional")
    solar.add_argument("--notes", default="", help="short note")
    solar.add_argument("--battery-wh", default=None, help="battery capacity in Wh")
    solar.add_argument("--soc", default=None, help="current battery charge percent, 0 to 100")
    solar.add_argument("--reserve-soc", default=None, help="reserve battery charge percent, 0 to 100")
    solar.add_argument("--solar-w", default=None, help="solar panel watts")
    solar.add_argument("--sun-hours", default=None, help="sun hours per day, 0 to 24")
    solar.add_argument("--json", action="store_true")
    add_common(solar, include_verify=False)

    water = subparsers.add_parser(
        "water-quality-log", help="Water Quality Log: local water readings with review flags, never a safety verdict"
    )
    water.add_argument("action", choices=["record", "history", "status"], nargs="?", default="status")
    water.add_argument("args", nargs="*", help="record: SOURCE; history: optional SOURCE filter")
    water.add_argument("--source", default="", help="water source label")
    water.add_argument("--ph", default=None, help="pH reading, 0 to 14")
    water.add_argument("--turbidity", default=None, help="turbidity in NTU")
    water.add_argument("--chlorine", default=None, help="free chlorine in ppm")
    water.add_argument("--bacteria", default="not_tested", help="absent, present, or not_tested")
    water.add_argument("--on", default="", help="reading date, YYYY-MM-DD")
    water.add_argument("--notes", default="", help="short note")
    water.add_argument("--json", action="store_true")
    add_common(water, include_verify=False)

    pantry = subparsers.add_parser(
        "pantry-brain", help="Pantry Rotation Brain: use-first rotation plan from separate local pantry records"
    )
    pantry.add_argument("action", choices=["household", "add", "use", "status"], nargs="?", default="status")
    pantry.add_argument("args", nargs="*", help="household: PEOPLE; add: NAME QTY UNIT; use: ITEM_ID AMOUNT")
    pantry.add_argument("--people", default=None, help="number of people in the household")
    pantry.add_argument("--pets", default=0, help="number of pets in the household")
    pantry.add_argument("--name", default="", help="item name")
    pantry.add_argument("--quantity", default=None, help="quantity on hand")
    pantry.add_argument("--unit", default="", help="unit, for example cans, lb, gallons, or liters")
    pantry.add_argument("--category", default="food", help="food, water, or other")
    pantry.add_argument("--best-by", default="", help="best-by date, YYYY-MM-DD")
    pantry.add_argument("--target", default="", help="stock target quantity")
    pantry.add_argument("--opened-on", default="", help="date opened, YYYY-MM-DD")
    pantry.add_argument("--item", default="", help="item id for use")
    pantry.add_argument("--amount", default=None, help="amount to subtract from stock")
    pantry.add_argument("--notes", default="", help="short note")
    pantry.add_argument("--as-of", default="", help="optional date or ISO time for status")
    pantry.add_argument("--json", action="store_true")
    add_common(pantry, include_verify=False)

    fire = subparsers.add_parser(
        "fire-ready", help="Fire-Ready Checklist: local home fire-readiness self-check record"
    )
    fire.add_argument("action", choices=["setup", "status", "checklist"], nargs="?", default="status")
    fire.add_argument("args", nargs="*", help="no extra arguments")
    fire.add_argument("--smoke-alarms", action="store_true", help="smoke alarms are installed on every level")
    fire.add_argument("--smoke-tested-on", default="", help="date smoke alarms were last tested, YYYY-MM-DD")
    fire.add_argument("--co-alarm", action="store_true", help="a carbon monoxide alarm is installed")
    fire.add_argument("--co-tested-on", default="", help="date the CO alarm was last tested, YYYY-MM-DD")
    fire.add_argument("--extinguisher", action="store_true", help="a fire extinguisher is kept")
    fire.add_argument("--extinguisher-checked-on", default="", help="date the extinguisher was last checked, YYYY-MM-DD")
    fire.add_argument("--two-ways-out", action="store_true", help="two ways out of every room are planned and clear")
    fire.add_argument("--meeting-place", default="", help="safe meeting place outside")
    fire.add_argument("--drill-on", default="", help="date of the last home fire drill, YYYY-MM-DD")
    fire.add_argument("--notes", default="", help="short note")
    fire.add_argument("--as-of", default="", help="optional date or ISO time for status")
    fire.add_argument("--json", action="store_true")
    add_common(fire, include_verify=False)

    quiet = subparsers.add_parser(
        "quiet-guardian", help="Quiet Guardian: consent-based quiet-hours noise notes and calm boundary scripts"
    )
    quiet.add_argument("action", choices=["start", "log", "status", "script", "revoke"], nargs="?", default="status")
    quiet.add_argument("args", nargs="*", help="no extra arguments")
    quiet.add_argument("--quiet-start", default="22:00", help="quiet hours start in 24-hour time, HH:MM")
    quiet.add_argument("--quiet-end", default="07:00", help="quiet hours end in 24-hour time, HH:MM")
    quiet.add_argument("--label", default="", help="short place label, for example Home or Site 12")
    quiet.add_argument("--level", default="medium", help="noise level: low, medium, or high")
    quiet.add_argument("--what", default="", help="short note of what you heard")
    quiet.add_argument("--at", default="", help="noise date or ISO time")
    quiet.add_argument("--notes", default="", help="short note")
    quiet.add_argument("--consent", action="store_true", help="explicit consent to save quiet-hours notes")
    quiet.add_argument("--as-of", default="", help="optional date or ISO time for status")
    quiet.add_argument("--json", action="store_true")
    add_common(quiet, include_verify=False)

    barter = subparsers.add_parser(
        "barter-board", help="Barter Board: consent-based local offers and wants with local matching, no payments"
    )
    barter.add_argument(
        "action", choices=["start", "add", "list", "match", "close", "status", "revoke"], nargs="?", default="status"
    )
    barter.add_argument("args", nargs="*", help="start: BOARD; add: KIND ITEM; close: LISTING_ID")
    barter.add_argument("--name", default="", help="board name for start")
    barter.add_argument("--kind", default="", help="offer or want for add; optional filter for list")
    barter.add_argument("--item", default="", help="item or service")
    barter.add_argument("--details", default="", help="short details")
    barter.add_argument("--contact", default="", help="local contact method to show on the listing")
    barter.add_argument("--expires-on", default="", help="expiry date, YYYY-MM-DD")
    barter.add_argument("--note", default="", help="short close note")
    barter.add_argument("--consent", action="store_true", help="explicit consent to save board listings and contact details")
    barter.add_argument("--as-of", default="", help="optional date or ISO time for status or match")
    barter.add_argument("--json", action="store_true")
    add_common(barter, include_verify=False)


def cmd_salvage_passport(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "add":
            result = salvage_passport.add_item(
                root,
                _given(args, "name", positional, 0),
                source=args.source,
                intended_use=args.use,
                hazards=args.hazards,
                notes=args.notes,
            )
            lines = [result["message"]] + salvage_passport.format_detail(salvage_passport.show(root, result["item"]["id"]))
            _print(args, result, lines)
            return 0
        if action == "check":
            item_id = _given(args, "item", positional, 0)
            check = _given(args, "check", positional, 1)
            decision = _given(args, "result", positional, 2)
            by = str(args.by or "").strip()
            if not by:
                raise Round4Error("give --by NAME so the record says who did the check")
            result = salvage_passport.record_check(
                root,
                _required(item_id, "give an item id: offgrid salvage-passport check item-1 visual pass --by Sam"),
                _required(check, "give a check name: visual, function, safety, insulation, leak, or load"),
                _required(decision, "give a result: pass or fail"),
                performed_by=by,
                qualified=bool(args.qualified),
                notes=args.notes,
                on=args.date,
            )
            detail = salvage_passport.show(root, item_id)
            lines = [result["message"]] + salvage_passport.format_detail(detail)
            _print(args, result, lines)
            return 0
        if action == "show":
            item_id = _given(args, "item", positional, 0)
            detail = salvage_passport.show(root, _required(item_id, "give an item id: offgrid salvage-passport show item-1"))
            _print(args, detail, salvage_passport.format_detail(detail))
            return 0
        if action == "card":
            item_id = _given(args, "item", positional, 0)
            output = _given(args, "output", positional, 1)
            result = salvage_passport.write_card(
                root,
                _required(item_id, "give an item id: offgrid salvage-passport card item-1 card.md"),
                _required(output, "give a new output path: offgrid salvage-passport card item-1 card.md"),
            )
            _print(args, result, _message_lines(result))
            return 0
        report = salvage_passport.status(root)
        _print(args, report, salvage_passport.format_status(report))
        return 0
    except (Round4Error, ValueError, OSError) as exc:
        return _fail("Salvage Safety Passport", exc, args.json)
    return 1


def cmd_second_life_battery(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "grade":
            label = _given(args, "label", positional, 0)
            result = second_life_battery.grade_battery(
                root,
                label=_required(label, "give a battery label: offgrid second-life-battery grade \"House battery\" --chemistry agm --nominal-v 12 --rated-ah 100 --measured-ah 82"),
                chemistry=_required(args.chemistry, "give --chemistry"),
                nominal_v=_required(args.nominal_v, "give --nominal-v"),
                rated_ah=_required(args.rated_ah, "give --rated-ah"),
                measured_ah=args.measured_ah,
                condition=args.condition,
                rested_v=args.rested_v,
                measured_on=args.measured_on,
                notes=args.notes,
            )
            _print(args, result, second_life_battery.format_grade(result))
            return 0
        if action == "show":
            grade_id = _required(_given(args, "label", positional, 0), "give a battery record id: offgrid second-life-battery show battery-1")
            report = second_life_battery.show(root, grade_id)
            _print(args, report, second_life_battery.format_grade(report))
            return 0
        report = second_life_battery.history(root)
        _print(args, report, second_life_battery.format_history(report))
        return 0
    except (Round4Error, ValueError, OSError) as exc:
        return _fail("Second-Life Battery Grader", exc, args.json)
    return 1


def cmd_rig_clearance(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "rig":
            result = rig_clearance_scout.set_rig(
                root,
                height_ft=_required(args.height_ft, "give --height-ft for the rig"),
                width_ft=_required(args.width_ft, "give --width-ft for the rig"),
                weight_lb=_required(args.weight_lb, "give --weight-lb for the rig"),
                margin_in=args.margin_in,
            )
            _print(args, result, _message_lines(result))
            return 0
        if action == "add":
            name = _given(args, "name", positional, 0)
            location = _given(args, "location", positional, 1)
            result = rig_clearance_scout.add_obstacle(
                root,
                _required(name, "give an obstacle name: offgrid rig-clearance add \"Route 9 bridge\" \"Mile 12\" --height-ft 12 --source sign"),
                location=_required(location, "give the obstacle location"),
                height_ft=args.height_ft,
                width_ft=args.width_ft,
                weight_lb=args.weight_lb,
                source=_required(args.source, "give --source so you know where the limit came from"),
                checked_on=args.checked_on,
                notes=args.notes,
            )
            _print(args, result, _message_lines(result))
            return 0
        if action == "check":
            report = rig_clearance_scout.check(root, route=args.route)
            _print(args, report, rig_clearance_scout.format_check(report))
            return 0
        report = rig_clearance_scout.status(root)
        _print(args, report, rig_clearance_scout.format_status(report))
        return 0
    except (Round4Error, ValueError, OSError) as exc:
        return _fail("Rig Clearance Scout", exc, args.json)
    return 1


def cmd_caregiver_checkin(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "start":
            name = _given(args, "name", positional, 0)
            result = caregiver_checkin.start(
                root,
                _required(name, "give a person label: offgrid caregiver-checkin start \"Ruth\" --consent"),
                consent=bool(args.consent),
                interval_hours=args.interval_hours,
                window_hours=args.window_hours,
                now=_as_of(args),
            )
            _print(args, result, _message_lines(result) + [f"Consent saved at {result['consent_at']}."])
            return 0
        if action == "contact":
            name = _given(args, "name", positional, 0)
            method = _given(args, "method", positional, 1)
            result = caregiver_checkin.set_contact(
                root,
                _required(name, "give the contact name: offgrid caregiver-checkin contact Pat 555-0100"),
                _required(method, "give the contact method: offgrid caregiver-checkin contact Pat 555-0100"),
                now=_as_of(args),
            )
            _print(args, result, _message_lines(result))
            return 0
        if action == "log":
            status = _given(args, "status", positional, 0)
            result = caregiver_checkin.log_checkin(
                root,
                _required(status, "give a check-in status: ok, needs_help, or no_answer"),
                note=args.note,
                at=args.at,
                now=_as_of(args),
            )
            lines = _message_lines(result)
            if result.get("next_due_at"):
                lines.append("Next check-in due: " + str(result["next_due_at"]))
            _print(args, result, lines)
            return 0
        if action == "revoke":
            result = caregiver_checkin.revoke(root, now=_as_of(args))
            _print(args, result, _message_lines(result))
            return 0
        if action == "show":
            state = caregiver_checkin.current(root)
            plan = {
                "schema": state.get("schema"),
                "plan": state.get("plan"),
                "contact": state.get("contact"),
                "checkins": state.get("checkins"),
                "safety": safety_cards.get_card("family_plan"),
            }
            _print(args, plan, caregiver_checkin.format_plan(state))
            return 0
        if action == "card":
            output = _given(args, "output", positional, 0)
            result = caregiver_checkin.write_card(
                root,
                _required(output, "give a new output path: offgrid caregiver-checkin card card.md"),
                now=_as_of(args),
            )
            _print(args, result, _message_lines(result))
            return 0
        report = caregiver_checkin.status_report(root, now=_as_of(args))
        _print(args, report, caregiver_checkin.format_status(report))
        return 0
    except (Round4Error, ValueError, OSError) as exc:
        return _fail("Caregiver Check-In", exc, args.json)
    return 1


def cmd_solar_shed(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "add":
            name = _given(args, "name", positional, 0)
            result = solar_load_shed.add_load(
                root,
                _required(name, "give a load name: offgrid solar-shed add \"Fridge\" --watts 60 --hours 8 --priority critical"),
                watts=_required(args.watts, "give --watts"),
                hours_per_day=_required(args.hours, "give --hours"),
                priority=args.priority,
                notes=args.notes,
            )
            _print(args, result, _message_lines(result))
            return 0
        if action == "plan":
            for flag, label in (
                ("battery_wh", "--battery-wh"),
                ("soc", "--soc"),
                ("reserve_soc", "--reserve-soc"),
                ("solar_w", "--solar-w"),
                ("sun_hours", "--sun-hours"),
            ):
                if getattr(args, flag) is None:
                    raise Round4Error(f"give {label} for the plan")
            report = solar_load_shed.plan(
                root,
                battery_wh=args.battery_wh,
                soc_pct=args.soc,
                reserve_soc_pct=args.reserve_soc,
                solar_w=args.solar_w,
                sun_hours=args.sun_hours,
            )
            _print(args, report, solar_load_shed.format_plan(report))
            return 0
        report = solar_load_shed.status(root)
        _print(args, report, solar_load_shed.format_status(report))
        return 0
    except (Round4Error, ValueError, OSError) as exc:
        return _fail("Solar Load-Shedder", exc, args.json)
    return 1


def cmd_water_quality_log(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "record":
            source = _given(args, "source", positional, 0)
            report = water_quality_log.record(
                root,
                _required(source, "give a water source: offgrid water-quality-log record \"Rain barrel\" --ph 7.2 --bacteria absent"),
                ph=args.ph,
                turbidity=args.turbidity,
                chlorine=args.chlorine,
                bacteria=args.bacteria,
                on=args.on,
                notes=args.notes,
            )
            _print(args, report, water_quality_log.format_reading(report))
            return 0
        if action == "history":
            source = _given(args, "source", positional, 0)
            report = water_quality_log.history(root, source=source)
            _print(args, report, water_quality_log.format_history(report))
            return 0
        report = water_quality_log.status(root)
        _print(args, report, water_quality_log.format_status(report))
        return 0
    except (Round4Error, ValueError, OSError) as exc:
        return _fail("Water Quality Log", exc, args.json)
    return 1


def cmd_pantry_brain(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "household":
            people = _given(args, "people", positional, 0)
            if not people and args.people is None:
                raise Round4Error("give the number of people: offgrid pantry-brain household 2 --pets 1")
            result = pantry_brain.set_household(
                root,
                people if people != "" else args.people,
                pets=args.pets,
                now=_as_of(args),
            )
            _print(args, result, _message_lines(result))
            return 0
        if action == "add":
            name = _given(args, "name", positional, 0)
            quantity = _given(args, "quantity", positional, 1) if len(positional) > 1 else args.quantity
            unit = _given(args, "unit", positional, 2)
            result = pantry_brain.add_item(
                root,
                _required(name, "give an item name: offgrid pantry-brain add \"Rice\" 5 lb --best-by 2027-06-01"),
                _required(quantity, "give a quantity"),
                _required(unit, "give a unit, for example cans, lb, gallons, or liters"),
                category=args.category,
                best_by=args.best_by,
                target=args.target,
                opened_on=args.opened_on,
                notes=args.notes,
                now=_as_of(args),
            )
            _print(args, result, _message_lines(result))
            return 0
        if action == "use":
            item_id = _given(args, "item", positional, 0)
            amount = _given(args, "amount", positional, 1) if len(positional) > 1 else args.amount
            result = pantry_brain.use_item(
                root,
                _required(item_id, "give a pantry item id: offgrid pantry-brain use pantry-1 1"),
                _required(amount, "give an amount used"),
                now=_as_of(args),
            )
            _print(args, result, _message_lines(result))
            return 0
        report = pantry_brain.status(root, now=_as_of(args))
        _print(args, report, pantry_brain.format_status(report))
        return 0
    except (Round4Error, ValueError, OSError) as exc:
        return _fail("Pantry Rotation Brain", exc, args.json)
    return 1


def cmd_fire_ready(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        if action == "setup":
            result = fire_ready_checklist.setup(
                root,
                smoke_alarms=bool(args.smoke_alarms),
                smoke_tested_on=args.smoke_tested_on,
                co_alarm=bool(args.co_alarm),
                co_tested_on=args.co_tested_on,
                extinguisher=bool(args.extinguisher),
                extinguisher_checked_on=args.extinguisher_checked_on,
                two_ways_out=bool(args.two_ways_out),
                meeting_place=args.meeting_place,
                drill_on=args.drill_on,
                notes=args.notes,
            )
            report = fire_ready_checklist.status(root, now=_as_of(args))
            lines = [result["message"]] + fire_ready_checklist.format_status(report)
            _print(args, {"setup": result, "status": report}, lines)
            return 0
        if action == "checklist":
            report = fire_ready_checklist.checklist()
            _print(args, report, fire_ready_checklist.format_checklist(report))
            return 0
        report = fire_ready_checklist.status(root, now=_as_of(args))
        _print(args, report, fire_ready_checklist.format_status(report))
        return 0
    except (Round4Error, ValueError, OSError) as exc:
        return _fail("Fire-Ready Checklist", exc, args.json)
    return 1


def cmd_quiet_guardian(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        if action == "start":
            result = quiet_guardian.start(
                root,
                quiet_start=args.quiet_start,
                quiet_end=args.quiet_end,
                label=args.label,
                consent=bool(args.consent),
                now=_as_of(args),
            )
            _print(args, result, _message_lines(result))
            return 0
        if action == "log":
            result = quiet_guardian.log_noise(
                root,
                level=args.level,
                what=args.what,
                at=args.at,
                notes=args.notes,
                now=_as_of(args),
            )
            _print(args, result, _message_lines(result))
            return 0
        if action == "script":
            report = quiet_guardian.script(root)
            _print(args, report, quiet_guardian.format_script(report))
            return 0
        if action == "revoke":
            result = quiet_guardian.revoke(root, now=_as_of(args))
            _print(args, result, _message_lines(result))
            return 0
        report = quiet_guardian.status_report(root, now=_as_of(args))
        _print(args, report, quiet_guardian.format_status(report))
        return 0
    except (Round4Error, ValueError, OSError) as exc:
        return _fail("Quiet Guardian", exc, args.json)
    return 1


def cmd_barter_board(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "start":
            name = _given(args, "name", positional, 0)
            result = barter_board.start(
                root,
                _required(name, "give a board name: offgrid barter-board start \"Ridge barter board\" --consent"),
                consent=bool(args.consent),
                now=_as_of(args),
            )
            _print(args, result, _message_lines(result))
            return 0
        if action == "add":
            if len(positional) >= 2:
                kind = positional[0]
                item = positional[1]
            elif len(positional) == 1:
                if str(positional[0]).strip().lower() in barter_board.KINDS:
                    kind = positional[0]
                    item = args.item
                else:
                    kind = args.kind
                    item = positional[0]
            else:
                kind = args.kind
                item = args.item
            result = barter_board.add_listing(
                root,
                _required(kind, "give a listing kind and item: offgrid barter-board add offer \"Extra hand tools\" --contact \"site 12 mailbox\""),
                _required(item, "give the item or service to list"),
                details=args.details,
                contact=args.contact,
                expires_on=args.expires_on,
                now=_as_of(args),
            )
            _print(args, result, _message_lines(result))
            return 0
        if action == "list":
            report = barter_board.list_listings(root, kind=args.kind, now=_as_of(args))
            _print(args, report, barter_board.format_listings(report))
            return 0
        if action == "match":
            report = barter_board.match(root, now=_as_of(args))
            _print(args, report, barter_board.format_matches(report))
            return 0
        if action == "close":
            listing_id = _given(args, "item", positional, 0)
            result = barter_board.close_listing(
                root,
                _required(listing_id, "give a listing id: offgrid barter-board close listing-1"),
                note=args.note,
                now=_as_of(args),
            )
            _print(args, result, _message_lines(result))
            return 0
        if action == "revoke":
            result = barter_board.revoke(root, now=_as_of(args))
            _print(args, result, _message_lines(result))
            return 0
        report = barter_board.status_report(root, now=_as_of(args))
        _print(args, report, barter_board.format_status(report))
        return 0
    except (Round4Error, ValueError, OSError) as exc:
        return _fail("Barter Board", exc, args.json)
    return 1


HANDLERS = {
    "salvage-passport": cmd_salvage_passport,
    "second-life-battery": cmd_second_life_battery,
    "rig-clearance": cmd_rig_clearance,
    "caregiver-checkin": cmd_caregiver_checkin,
    "solar-shed": cmd_solar_shed,
    "water-quality-log": cmd_water_quality_log,
    "pantry-brain": cmd_pantry_brain,
    "fire-ready": cmd_fire_ready,
    "quiet-guardian": cmd_quiet_guardian,
    "barter-board": cmd_barter_board,
}
