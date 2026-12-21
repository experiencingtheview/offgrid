"""CLI parsers and handlers for the round ten follow-ups."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional

from . import (
    elder_translator,
    fermentation_coach,
    memory_lane,
    offgrid_census,
    pest_id_response,
    river_watch,
    round10_common,
    solar_array_builder,
    solar_panel_doctor,
    tool_library,
    vehicle_seasons,
)
from .round10_common import Round10Error


def _workspace(args: Any) -> Path:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser().resolve()
    if not root.is_dir():
        raise Round10Error(f"workspace does not exist: {root}")
    return root


def _print(args: Any, data: Any, lines: List[str]) -> None:
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    else:
        for line in lines:
            if line is not None and str(line) != "":
                print(line)


def _fail(label: str, exc: Exception, as_json: bool, code: int = 1) -> int:
    if as_json:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
    else:
        print(f"{label}: {exc}")
    return code


def _positional(args: Any) -> List[str]:
    return [str(part) for part in (getattr(args, "args", None) or [])]


def _as_of(args: Any) -> Optional[datetime]:
    value = str(getattr(args, "as_of", "") or "").strip()
    if not value:
        return None
    return round10_common.parse_datetime(value, "as of")


def add_parsers(subparsers: Any, add_common: Any) -> None:
    river = subparsers.add_parser("river-watch", help="River & Arroyo Watch: local flash-flood trend warning from readings you enter")
    river.add_argument("action", choices=["configure", "record", "watch", "status", "history"])
    river.add_argument("args", nargs="*", help="configure: LOCATION REFERENCE; record: WATER_CM")
    river.add_argument("--location", default="", help="configure: short place name")
    river.add_argument("--reference", default="", help="configure: fixed local mark you read from")
    river.add_argument("--bankfull-cm", default=None, help="configure: your bank-full mark in cm")
    river.add_argument("--danger-cm", default=None, help="configure: your danger mark in cm, higher than bank-full")
    river.add_argument("--rise-watch", default=5, help="configure: watch rise rate in cm per hour")
    river.add_argument("--rise-danger", default=15, help="configure: danger rise rate in cm per hour")
    river.add_argument("--rain-warning", default=25, help="configure: rain watch limit in mm")
    river.add_argument("--water-cm", default=None, help="record: water level in cm")
    river.add_argument("--observed-at", default="", help="record: ISO date/time of the reading (default now)")
    river.add_argument("--rain-mm", default=None, help="record: rain since last reading in mm (optional)")
    river.add_argument("--notes", default="", help="short note")
    river.add_argument("--as-of", default="", help="optional date or ISO time for watch/status")
    river.add_argument("--json", action="store_true")
    add_common(river, include_verify=False)

    coach = subparsers.add_parser("fermentation-coach", help="Fermentation & Preservation Coach: strict sourced safety gates, no invented recipes or times")
    coach.add_argument("action", choices=["plan", "log", "batches", "status"])
    coach.add_argument("args", nargs="*", help="plan/log: FOOD_TYPE METHOD")
    coach.add_argument("--food", default="", help="food type for plan or log")
    coach.add_argument("--method", default="", help="preservation method for plan or log")
    coach.add_argument("--source-url", default="", help="log: https tested recipe source from an official or extension site")
    coach.add_argument("--checked-on", default="", help="log: date YYYY-MM-DD you checked the recipe source")
    coach.add_argument("--batch-name", default="", help="log: optional batch label")
    coach.add_argument("--recipe-title", default="", help="log: optional recipe title")
    coach.add_argument("--altitude-ft", default=0, help="log: altitude in feet (the recipe still sets the process)")
    coach.add_argument("--notes", default="", help="short note")
    coach.add_argument("--json", action="store_true")
    add_common(coach, include_verify=False)

    elder = subparsers.add_parser("elder-translator", help="Elder Tech Translator: big-button plain-language and voice-first tech help")
    elder.add_argument("action", choices=["translate", "topics", "page"], nargs="?", default="translate")
    elder.add_argument("args", nargs="*", help="translate: a tech word or short phrase")
    elder.add_argument("--speak", action="store_true", help="speak the answer with the local voice engine when available")
    elder.add_argument("--output", default="", help="page: new HTML file path (never overwrites)")
    elder.add_argument("--json", action="store_true")
    add_common(elder, include_verify=False)

    doctor = subparsers.add_parser("solar-panel-doctor", help="Solar Panel Doctor: safe likely causes from panel readings you enter")
    doctor.add_argument("action", choices=["check", "history", "status"], nargs="?", default="status")
    doctor.add_argument("args", nargs="*", help="optional panel name for check")
    doctor.add_argument("--panel-name", default="", help="short panel label")
    doctor.add_argument("--watts", default=None, help="panel rated watts from the label")
    doctor.add_argument("--volts", default=None, help="measured operating volts")
    doctor.add_argument("--amps", default=None, help="measured operating amps")
    doctor.add_argument("--vmp", default=None, help="rated Vmp (optional)")
    doctor.add_argument("--imp", default=None, help="rated Imp (optional)")
    doctor.add_argument("--voc", default=None, help="rated open-circuit Voc (optional)")
    doctor.add_argument("--measured-voc", default=None, help="measured open-circuit Voc (optional)")
    doctor.add_argument("--sun", default="unknown", help="full, partial, low, or unknown")
    doctor.add_argument("--condition", default="", help="what you see: shade, dirt, damage, heat, age")
    doctor.add_argument("--safety-ack", action="store_true", help="confirm safe measurement: panel dry, no roof climbing, qualified person for live DC wiring")
    doctor.add_argument("--json", action="store_true")
    add_common(doctor, include_verify=False)

    pest = subparsers.add_parser("pest-response", help="Insect & Pest ID + Response: trait shortlist and safe response steps")
    pest.add_argument("action", choices=["list", "identify", "respond", "history", "status"], nargs="?", default="status")
    pest.add_argument("args", nargs="*", help="respond: PEST id")
    pest.add_argument("--traits", default="", help="comma list: wings,bites,standing_water,eight_legs,droppings,wood_damage,...")
    pest.add_argument("--where", default="unknown", help="home, bedroom, kitchen, bathroom, garden, yard, rig, wood, water, animal, unknown")
    pest.add_argument("--pest", default="", help="pest id for respond")
    pest.add_argument("--exposed", action="store_true", help="respond: someone was bitten or stung")
    pest.add_argument("--breathing-trouble", action="store_true", help="respond: trouble breathing or face/throat swelling")
    pest.add_argument("--embedded", action="store_true", help="respond: tick is attached")
    pest.add_argument("--droppings", action="store_true", help="respond: droppings are present")
    pest.add_argument("--heavy", action="store_true", help="respond: heavy infestation or damage")
    pest.add_argument("--as-of", default="", help="optional date or ISO time")
    pest.add_argument("--json", action="store_true")
    add_common(pest, include_verify=False)

    library = subparsers.add_parser("tool-library", help="Community Tool Library Heavy Edition: skill sign-off, checkouts, returns")
    library.add_argument("action", choices=["list", "add-tool", "sign-off", "checkout", "return", "repair", "status"])
    library.add_argument("args", nargs="*", help="add-tool: NAME; sign-off: BORROWER TOOL; checkout: TOOL BORROWER; return/repair: TOOL")
    library.add_argument("--name", default="", help="add-tool: tool name")
    library.add_argument("--category", default="power", help="hand, power, garden, ladder, trailer, kitchen, or other")
    library.add_argument("--light", action="store_true", help="add-tool: not a heavy tool (no sign-off required)")
    library.add_argument("--required-card", default="machinery", help="safety card id for the tool")
    library.add_argument("--max-loan-days", default=7, help="add-tool: loan limit, 1 to 90 days")
    library.add_argument("--notes", default="", help="short note")
    library.add_argument("--borrower", default="", help="sign-off/checkout: borrower name")
    library.add_argument("--tool", default="", help="tool id such as tool-1")
    library.add_argument("--skill", default="", help="sign-off: what the qualified person confirmed")
    library.add_argument("--signed-by", default="", help="sign-off: qualified person who checked the skill")
    library.add_argument("--safety-card-ack", action="store_true", help="sign-off: borrower reviewed the safety card")
    library.add_argument("--expires-on", default="", help="sign-off: expiry date YYYY-MM-DD (default 180 days)")
    library.add_argument("--signoff-id", default="", help="checkout: sign-off id")
    library.add_argument("--due-on", default="", help="checkout: due date YYYY-MM-DD")
    library.add_argument("--condition", default="good", help="return: good, needs_clean, or damaged")
    library.add_argument("--note", default="", help="repair: what was fixed")
    library.add_argument("--json", action="store_true")
    add_common(library, include_verify=False)

    vehicle = subparsers.add_parser("vehicle-seasons", help="Vehicle Winterization / Desertization: seasonal checklists with safety cards")
    vehicle.add_argument("action", choices=["plan", "start", "done", "status"])
    vehicle.add_argument("args", nargs="*", help="done: checklist item id")
    vehicle.add_argument("--mode", default="", help="winter or desert")
    vehicle.add_argument("--vehicle", default="van", help="car, van, rv, truck, or other")
    vehicle.add_argument("--has-water-system", action="store_true", help="vehicle has a fresh-water system")
    vehicle.add_argument("--pets", action="store_true", help="pets travel with you")
    vehicle.add_argument("--sleeps-inside", action="store_true", help="you sleep inside the vehicle")
    vehicle.add_argument("--item", default="", help="done: checklist item id")
    vehicle.add_argument("--note", default="", help="short note")
    vehicle.add_argument("--json", action="store_true")
    add_common(vehicle, include_verify=False)

    memory = subparsers.add_parser("memory-lane", help="Memory Lane Mapper: private local places and stories, manual export")
    memory.add_argument("action", choices=["add-place", "add-story", "list", "show", "export", "status"])
    memory.add_argument("args", nargs="*", help="add-place: NAME; show: PLACE; export: NEW.md")
    memory.add_argument("--name", default="", help="add-place: place name")
    memory.add_argument("--description", default="", help="add-place: short description")
    memory.add_argument("--lat", default=None, help="add-place: latitude (optional, stored privately)")
    memory.add_argument("--lon", default=None, help="add-place: longitude (optional, stored privately)")
    memory.add_argument("--place", default="", help="add-story: place id or name; show: place id or name")
    memory.add_argument("--title", default="", help="add-story: story title")
    memory.add_argument("--body", default="", help="add-story: story text")
    memory.add_argument("--told-by", default="", help="add-story: who told it (optional)")
    memory.add_argument("--year", default=None, help="add-story: year (optional)")
    memory.add_argument("--output", default="", help="export: new Markdown file path (never overwrites)")
    memory.add_argument("--include-coordinates", action="store_true", help="export: include private coordinates in the file")
    memory.add_argument("--json", action="store_true")
    add_common(memory, include_verify=False)

    array = subparsers.add_parser("solar-array-builder", help="Scavenged Solar Array Builder: keep mismatched panels separate and check cold Voc")
    array.add_argument("action", choices=["new", "add-panel", "build", "list", "show"])
    array.add_argument("args", nargs="*", help="new: NAME; add-panel: NAME")
    array.add_argument("--name", default="", help="array or panel name")
    array.add_argument("--max-voc", default=None, help="new: controller maximum DC input voltage")
    array.add_argument("--max-amps", default=None, help="new: controller maximum input current (needed for parallel strings)")
    array.add_argument("--watts", default=None, help="add-panel: rated watts")
    array.add_argument("--vmp", default=None, help="add-panel: rated Vmp")
    array.add_argument("--imp", default=None, help="add-panel: rated Imp")
    array.add_argument("--voc", default=None, help="add-panel: rated Voc")
    array.add_argument("--isc", default=None, help="add-panel: rated Isc (optional)")
    array.add_argument("--condition", default="", help="add-panel: condition note")
    array.add_argument("--json", action="store_true")
    add_common(array, include_verify=False)

    census = subparsers.add_parser("offgrid-census", help="OffGrid Census: anonymous opt-in local-only coarse choices, no upload")
    census.add_argument("action", choices=["status", "enable", "revoke", "submit", "report", "export"], nargs="?", default="status")
    census.add_argument("args", nargs="*", help="export: NEW.md")
    census.add_argument("--consent", action="store_true", help="enable: explicit opt-in")
    census.add_argument("--household", default="", help="submit: 1, 2, 3-4, 5+, prefer_not_to_say")
    census.add_argument("--setting", default="", help="submit: home, vehicle, boat, other, prefer_not_to_say")
    census.add_argument("--power", default="", help="submit: grid, solar, generator, none, mixed, prefer_not_to_say")
    census.add_argument("--water", default="", help="submit: mains, well, rain, stored, none, prefer_not_to_say")
    census.add_argument("--connection", default="", help="submit: offline, local_only, sometimes, often, prefer_not_to_say")
    census.add_argument("--output", default="", help="export: new local Markdown file path (never overwrites)")
    census.add_argument("--json", action="store_true")
    add_common(census, include_verify=False)


def cmd_river_watch(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "configure":
            location = args.location or (positional[0] if positional else "")
            reference = args.reference or (positional[1] if len(positional) > 1 else "")
            result = river_watch.configure(
                root, location, reference,
                bankfull_cm=args.bankfull_cm, danger_cm=args.danger_cm,
                rise_watch_cm_per_hour=args.rise_watch, rise_danger_cm_per_hour=args.rise_danger,
                rain_warning_mm=args.rain_warning,
            )
            _print(args, result, [result["message"]] + river_watch.format_report({"location_name": result["config"]["location_name"], "level": "unknown", "plain": "Watch configured. No readings yet.", "note": "Local watch only. Not an official flood warning.", "safety": result["safety"]}))
            return 0
        if action == "record":
            water = args.water_cm if args.water_cm is not None else (positional[0] if positional else None)
            result = river_watch.record(root, water, observed_at=args.observed_at or None, rain_mm=args.rain_mm, notes=args.notes)
            _print(args, result, river_watch.format_report(dict(result["evaluation"], alert_id=result["evaluation"].get("alert_id") or "", official_warning_note="Local watch only. Not an official flood warning.")))
            return 0
        if action == "watch":
            report = river_watch.watch(root, now=_as_of(args))
            _print(args, report, river_watch.format_report(report))
            return 0
        if action == "status":
            report = river_watch.status(root, now=_as_of(args))
            lines = river_watch.format_report(report) if report.get("configured") else [report["message"], report["note"], river_watch._card()["stop_line"]]
            _print(args, report, lines)
            return 0
        if action == "history":
            rows = river_watch.history(root)
            lines = [f"River watch readings: {len(rows)}"] + [f"  {row['id']}: {row['water_cm']:g} cm at {row['observed_at']}" for row in rows]
            _print(args, {"readings": rows}, lines)
            return 0
    except (Round10Error, ValueError, OSError) as exc:
        return _fail("River & Arroyo Watch", exc, args.json)
    return 2


def cmd_fermentation_coach(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "plan":
            food = args.food or (positional[0] if positional else "")
            method = args.method or (positional[1] if len(positional) > 1 else "")
            report = fermentation_coach.plan(food, method)
            _print(args, report, fermentation_coach.format_plan(report))
            return 0
        if action == "log":
            food = args.food or (positional[0] if positional else "")
            method = args.method or (positional[1] if len(positional) > 1 else "")
            result = fermentation_coach.log_batch(
                root, food, method, args.source_url, args.checked_on,
                batch_name=args.batch_name, recipe_title=args.recipe_title, notes=args.notes, altitude_ft=args.altitude_ft,
            )
            _print(args, result, fermentation_coach.format_batch(result))
            return 0
        if action == "batches":
            rows = fermentation_coach.batches(root)
            lines = [f"Preservation batches: {len(rows)}"] + [f"  {row['id']}: {row['food_type']} / {row['method']} from {row['recipe_source_url']} (checked {row['source_checked_on']})" for row in rows]
            _print(args, {"batches": rows}, lines)
            return 0
        if action == "status":
            report = fermentation_coach.status(root)
            lines = [f"Preservation batches: {report['count']}", report["note"], "Sources:"] + [f"  - {s['authority']}: {s['url']} (checked {s['checked_on']})" for s in report["sources"]]
            _print(args, report, lines)
            return 0
    except (Round10Error, ValueError, OSError) as exc:
        return _fail("Fermentation & Preservation Coach", exc, args.json)
    return 2


def cmd_elder_translator(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "translate":
            phrase = " ".join(positional).strip()
            if not phrase:
                raise Round10Error("give a word or phrase: offgrid elder-translator translate \"Wi-Fi\"")
            result = elder_translator.speak_translation(phrase) if args.speak else elder_translator.translate(phrase)
            _print(args, result, elder_translator.format_translation(result))
            return 0
        if action == "topics":
            rows = elder_translator.topics()
            _print(args, {"topics": rows, "count": len(rows), "note": "Fixed local list. No AI or internet."}, elder_translator.format_topics(rows))
            return 0
        if action == "page":
            result = elder_translator.make_page(args.output)
            _print(args, result, [result["message"], result["voice_first"], result["note"]])
            return 0
    except (Round10Error, ValueError, OSError) as exc:
        return _fail("Elder Tech Translator", exc, args.json)
    return 2


def cmd_solar_panel_doctor(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "check":
            result = solar_panel_doctor.check(
                root,
                panel_name=args.panel_name or (" ".join(positional).strip() or "Panel"),
                rated_watts=args.watts, measured_volts=args.volts, measured_amps=args.amps,
                rated_vmp=args.vmp, rated_imp=args.imp, rated_voc=args.voc, measured_voc=args.measured_voc,
                sun=args.sun, condition=args.condition, safety_ack=bool(args.safety_ack),
            )
            _print(args, result, solar_panel_doctor.format_diagnosis(result))
            return 0
        if action == "history":
            rows = solar_panel_doctor.history(root)
            lines = [f"Solar panel diagnoses: {len(rows)}"] + [f"  {row['id']}: {row['panel_name']} -> {row['verdict']} ({row['measured_watts']} W of {row['rated_watts']} W)" for row in rows]
            _print(args, {"history": rows}, lines)
            return 0
        if action == "status":
            report = solar_panel_doctor.status(root)
            lines = [report["message"], f"Saved diagnoses: {report['count']}", "Note: " + report["note"]]
            _print(args, report, lines)
            return 0
    except (Round10Error, ValueError, OSError) as exc:
        return _fail("Solar Panel Doctor", exc, args.json)
    return 2


def cmd_pest_response(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "list":
            rows = pest_id_response.list_pests()
            _print(args, {"pests": rows}, ["Pest ids:"] + [f"  {row['id']}: {row['name']}" for row in rows])
            return 0
        if action == "identify":
            result = pest_id_response.identify(root, args.traits, where=args.where, now=_as_of(args))
            _print(args, result, pest_id_response.format_identification(result))
            return 0
        if action == "respond":
            pest = args.pest or (positional[0] if positional else "")
            if not pest:
                raise Round10Error("give a pest id: offgrid pest-response respond mosquito --exposed")
            result = pest_id_response.respond(
                root, pest, exposed=bool(args.exposed), breathing_trouble=bool(args.breathing_trouble),
                embedded=bool(args.embedded), droppings=bool(args.droppings), heavy=bool(args.heavy), now=_as_of(args),
            )
            _print(args, result, pest_id_response.format_response(result))
            return 0
        if action == "history":
            report = pest_id_response.history(root)
            lines = ["Pest history (local only):", f"  Identifications: {len(report['identifications'])}", f"  Responses: {len(report['responses'])}", report["note"]]
            _print(args, report, lines)
            return 0
        if action == "status":
            report = pest_id_response.status(root)
            lines = ["Insect & Pest ID + Response", f"Saved items: {report['count']}", report["note"], report["safety"]["stop_line"]]
            _print(args, report, lines)
            return 0
    except (Round10Error, ValueError, OSError) as exc:
        return _fail("Insect & Pest ID + Response", exc, args.json)
    return 2


def cmd_tool_library(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "add-tool":
            name = args.name or (positional[0] if positional else "")
            result = tool_library.add_tool(
                root, name, category=args.category, heavy=not bool(args.light),
                required_card=args.required_card, max_loan_days=args.max_loan_days, notes=args.notes,
            )
            _print(args, result, [result["message"], "Required card: " + result["safety"]["title"], result["note"]])
            return 0
        if action == "sign-off":
            borrower = args.borrower or (positional[0] if positional else "")
            tool = args.tool or (positional[1] if len(positional) > 1 else "")
            result = tool_library.sign_off(
                root, borrower, tool, skill=args.skill, signed_by=args.signed_by,
                safety_card_ack=bool(args.safety_card_ack), expires_on=args.expires_on or None, notes=args.notes,
            )
            _print(args, result, [result["message"], result["note"], result["safety"]["stop_line"]])
            return 0
        if action == "checkout":
            tool = args.tool or (positional[0] if positional else "")
            borrower = args.borrower or (positional[1] if len(positional) > 1 else "")
            result = tool_library.checkout(root, tool, borrower, signoff_id=args.signoff_id, due_on=args.due_on or None)
            _print(args, result, [result["message"], result["note"], "Card: " + result["safety"]["title"], result["safety"]["stop_line"]])
            return 0
        if action == "return":
            tool = args.tool or (positional[0] if positional else "")
            result = tool_library.return_tool(root, tool, condition=args.condition, notes=args.notes)
            _print(args, result, [result["message"], result["next_step"]])
            return 0
        if action == "repair":
            tool = args.tool or (positional[0] if positional else "")
            result = tool_library.repair(root, tool, note=args.note or args.notes)
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action in ("list", "status"):
            report = tool_library.status(root)
            _print(args, report, tool_library.format_status(report))
            return 0
    except (Round10Error, ValueError, OSError) as exc:
        return _fail("Community Tool Library", exc, args.json)
    return 2


def cmd_vehicle_seasons(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        if action == "plan":
            report = vehicle_seasons.plan(
                args.mode, args.vehicle, has_water_system=bool(args.has_water_system),
                pets=bool(args.pets), sleeps_inside=bool(args.sleeps_inside),
            )
            row = {"id": "(preview)", "mode": report["mode"], "vehicle_type": report["vehicle_type"], "flags": report["flags"], "items": report["items"], "safety": report["safety"]}
            lines = vehicle_seasons.format_plan(row) + ["Note: " + report["note"]]
            _print(args, report, lines)
            return 0
        if action == "start":
            result = vehicle_seasons.start(
                root, args.mode, args.vehicle, has_water_system=bool(args.has_water_system),
                pets=bool(args.pets), sleeps_inside=bool(args.sleeps_inside),
            )
            row = dict(result["plan"], safety=result["safety"])
            _print(args, result, [result["message"]] + vehicle_seasons.format_plan(row) + ["Note: " + result["note"]])
            return 0
        if action == "done":
            item = args.item or " ".join(_positional(args)).strip()
            if not item:
                raise Round10Error("give a checklist item id: offgrid vehicle-seasons done winter_kit")
            result = vehicle_seasons.done(root, item, note=args.note)
            report = vehicle_seasons.status(root)
            _print(args, result, [result["message"]] + vehicle_seasons.format_status(report))
            return 0
        if action == "status":
            report = vehicle_seasons.status(root)
            _print(args, report, vehicle_seasons.format_status(report))
            return 0
    except (Round10Error, ValueError, OSError) as exc:
        return _fail("Vehicle Seasons", exc, args.json)
    return 2


def cmd_memory_lane(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "add-place":
            name = args.name or (positional[0] if positional else "")
            result = memory_lane.add_place(root, name, description=args.description, lat=args.lat, lon=args.lon)
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "add-story":
            place = args.place or (positional[0] if positional else "")
            title = args.title or (positional[1] if len(positional) > 1 else "")
            body = args.body or (positional[2] if len(positional) > 2 else "")
            result = memory_lane.add_story(root, place, title, body, told_by=args.told_by, year=args.year)
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "list":
            report = memory_lane.list_places(root)
            _print(args, report, memory_lane.format_list(report))
            return 0
        if action == "show":
            place = args.place or (positional[0] if positional else "")
            result = memory_lane.show_place(root, place)
            _print(args, result, memory_lane.format_place(result))
            return 0
        if action == "export":
            output = args.output or (positional[0] if positional else "")
            result = memory_lane.export_stories(root, output, include_coordinates=bool(args.include_coordinates))
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "status":
            report = memory_lane.status(root)
            _print(args, report, ["Memory Lane Mapper (private)", f"Places: {report['places']}, stories: {report['stories']}", report["note"]])
            return 0
    except (Round10Error, ValueError, OSError) as exc:
        return _fail("Memory Lane Mapper", exc, args.json)
    return 2


def cmd_solar_array_builder(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "new":
            name = args.name or " ".join(positional).strip()
            result = solar_array_builder.new_array(root, name, max_controller_voc=args.max_voc, max_controller_amps=args.max_amps)
            _print(args, result, [result["message"], result["note"], result["safety"]["stop_line"]])
            return 0
        if action == "add-panel":
            name = args.name or " ".join(positional).strip()
            result = solar_array_builder.add_panel(
                root, name, watts=args.watts, vmp=args.vmp, imp=args.imp, voc=args.voc,
                isc=args.isc, condition=args.condition,
            )
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "build":
            result = solar_array_builder.build(root)
            _print(args, result, solar_array_builder.format_design(result))
            return 0
        if action == "list":
            report = solar_array_builder.list_arrays(root)
            lines = ["Solar array projects:"] + [f"  {row['id']}: {row['name']} ({row['panels']} panels, controller limit {row['max_controller_voc']:g} V)" + (" [built]" if row["has_build"] else "") for row in report["arrays"]]
            if not report["arrays"]:
                lines.append("  No projects yet. Run: offgrid solar-array-builder new \"Camp array\" --max-voc 100")
            lines.append(report["note"])
            _print(args, report, lines)
            return 0
        if action == "show":
            report = solar_array_builder.show_array(root)
            array = report["array"]
            if report.get("built"):
                lines = solar_array_builder.format_design({"design": report["built"], "warnings": report["built"].get("warnings"), "next_step": "Run: offgrid solar-array-builder build --json for the saved design.", "safety": report["safety"]})
            else:
                lines = [f"Array {array['id']}: {array['name']}  |  Controller limit: {array['max_controller_voc']:g} V", f"Panels: {len(array['panels'])}"]
                lines.extend(f"  - {p['id']}: {p['name']} {p['watts']:g} W, Vmp {p['vmp']} V, Imp {p['imp']} A, Voc {p['voc']} V" for p in array["panels"])
                lines.append("No build yet. Add panels, then run: offgrid solar-array-builder build")
            lines.append(report["note"])
            _print(args, report, lines)
            return 0
    except (Round10Error, ValueError, OSError) as exc:
        return _fail("Solar Array Builder", exc, args.json)
    return 2


def _census_lines(report: dict) -> List[str]:
    lines = ["OffGrid Census Summary (anonymous, local only)", f"Responses included: {report['responses']}", f"Withdrawn responses excluded: {report['withdrawn_responses']}"]
    for field, values in (report.get("counts") or {}).items():
        parts = [f"{choice}: {count}" for choice, count in values.items() if count]
        lines.append(f"  {field}: " + (", ".join(parts) if parts else "no active response"))
    lines.append(report["note"])
    return lines


def cmd_offgrid_census(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "status":
            report = offgrid_census.status(root)
            _print(args, report, offgrid_census.format_status(report))
            return 0
        if action == "enable":
            result = offgrid_census.enable(root, consent=bool(args.consent))
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "revoke":
            result = offgrid_census.revoke(root)
            _print(args, result, [result["message"]] + offgrid_census.format_status(result["status"]))
            return 0
        if action == "submit":
            result = offgrid_census.submit(
                root, household=args.household, setting=args.setting, power=args.power,
                water=args.water, connection=args.connection,
            )
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "report":
            report = offgrid_census.report(root)
            _print(args, report, _census_lines(report))
            return 0
        if action == "export":
            output = args.output or (positional[0] if positional else "")
            result = offgrid_census.export_report(root, output)
            _print(args, result, [result["message"], result["note"]])
            return 0
    except (Round10Error, ValueError, OSError) as exc:
        return _fail("OffGrid Census", exc, args.json)
    return 2


HANDLERS = {
    "river-watch": cmd_river_watch,
    "fermentation-coach": cmd_fermentation_coach,
    "elder-translator": cmd_elder_translator,
    "solar-panel-doctor": cmd_solar_panel_doctor,
    "pest-response": cmd_pest_response,
    "tool-library": cmd_tool_library,
    "vehicle-seasons": cmd_vehicle_seasons,
    "memory-lane": cmd_memory_lane,
    "solar-array-builder": cmd_solar_array_builder,
    "offgrid-census": cmd_offgrid_census,
}
