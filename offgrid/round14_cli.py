"""CLI parsers and handlers for the round fourteen product follow-ups."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import (
    decade_archive,
    evac_drills,
    machine_first_aid,
    mesh_health_map,
    radio_station_kit,
    round14_common,
    safety_cards,
    seed_stories,
    solar_cooking,
    vehicle_dwelling,
    water_rules,
    workshop_planner,
)
from .round14_common import Round14Error


def _workspace(args: Any) -> Path:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser().resolve()
    if not root.is_dir():
        raise Round14Error(f"workspace does not exist: {root}")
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


def _comma(value: Any) -> List[str]:
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def _as_of(args: Any) -> Optional[datetime]:
    value = str(getattr(args, "as_of", "") or "").strip()
    if not value:
        return None
    return round14_common.parse_datetime(value, "as of")


def add_parsers(subparsers: Any, add_common: Any) -> None:
    vehicle = subparsers.add_parser(
        "vehicle-dwelling", help="Vehicle Dwelling Stealth & Safety: CO, ventilation, and legal-awareness check"
    )
    vehicle.add_argument("action", choices=["assess", "status", "checklist"], nargs="?", default="status")
    vehicle.add_argument("--vehicle", default="", help="short vehicle label")
    vehicle.add_argument("--cook-fuel", default="none", help="none, electric, propane, butane, alcohol, wood, charcoal, diesel, gasoline, or kerosene")
    vehicle.add_argument("--heat-fuel", default="none", help="none, electric, propane, butane, diesel, kerosene, wood, or charcoal")
    vehicle.add_argument("--windows-sealed", action="store_true", help="windows and vents are closed")
    vehicle.add_argument("--vent-open", action="store_true", help="a window, vent, or fan is open")
    vehicle.add_argument("--co-alarm", action="store_true", help="a working CO alarm is installed inside")
    vehicle.add_argument("--engine-running", action="store_true", help="engine is running while you stay or sleep inside")
    vehicle.add_argument("--location-type", default="unknown", help="unknown, public_land, private_property, street, or campground")
    vehicle.add_argument("--local-rules-checked", action="store_true", help="you checked current local parking, occupancy, waste, and fire rules")
    vehicle.add_argument("--json", action="store_true")
    add_common(vehicle, include_verify=False)

    evac = subparsers.add_parser(
        "evac-drills", help="Flood & Fire Evacuation Drills: local plan, guided steps, status, and script"
    )
    evac.add_argument("action", choices=["templates", "plan", "start", "step", "complete", "status", "script"])
    evac.add_argument("args", nargs="*", help="templates/script/start: optional KIND; plan: KIND MEETING_PLACE; step: DRILL_ID STEP_ID; complete: DRILL_ID")
    evac.add_argument("--kind", default="", help="fire or flood")
    evac.add_argument("--meeting-place", default="", help="safe meeting place for the drill plan")
    evac.add_argument("--routes", default="", help="local escape or higher-ground routes")
    evac.add_argument("--notes", default="", help="plan or completion notes")
    evac.add_argument("--minutes", default=None, help="optional measured drill minutes")
    evac.add_argument("--as-of", default="", help="optional date or ISO time for status")
    evac.add_argument("--json", action="store_true")
    add_common(evac, include_verify=False)

    solar = subparsers.add_parser(
        "solar-cooking", help="Solar Cooking Planner: safe minimum temperatures, sun window, and conservative time estimate"
    )
    solar.add_argument("--food", required=True, help="poultry, ground_meat, beef_pork_fish, leftovers, egg_dishes, or vegetables")
    solar.add_argument("--cooker", required=True, help="box, panel, or parabolic")
    solar.add_argument("--sun-hours", required=True, help="forecast sun hours")
    solar.add_argument("--ambient-f", default=70, help="air temperature in F")
    solar.add_argument("--wind", default="low", help="low, medium, or high")
    solar.add_argument("--load", default="medium", help="small, medium, or large")
    solar.add_argument("--measured-temp", default=None, help="food thermometer reading in F")
    solar.add_argument("--start-temp", default=None, help="starting food temperature in F")
    solar.add_argument("--no-keep-cold", action="store_true", help="food was not kept cold before cooking")
    solar.add_argument("--json", action="store_true")
    add_common(solar, include_verify=False)

    mesh = subparsers.add_parser(
        "mesh-health-map", help="Community Mesh Health Map: opt-in blurred grid cells, never exact coordinates"
    )
    mesh.add_argument("action", choices=["status", "enable", "disable", "record", "bulletin", "receive", "map"])
    mesh.add_argument("args", nargs="*", help="receive: optional FILE; map: NEW_HTML_FILE")
    mesh.add_argument("--consent", action="store_true", help="explicit consent to enable blurred sharing")
    mesh.add_argument("--grid-degrees", default=1.0, help="coarse grid size from 0.25 to 5 degrees")
    mesh.add_argument("--lat", default=None, help="latitude, rounded to a cell at once")
    mesh.add_argument("--lon", default=None, help="longitude, rounded to a cell at once")
    mesh.add_argument("--signal", default="ok", help="good, ok, or weak")
    mesh.add_argument("--battery", default=None, help="battery percent, stored only as a coarse bucket")
    mesh.add_argument("--recency", default="under_24h", help="under_1h, under_24h, or older")
    mesh.add_argument("--json", action="store_true")
    add_common(mesh, include_verify=False)

    seed = subparsers.add_parser(
        "seed-stories", help="Heritage Seed Story Keeper: provenance, grow notes, stories, and shareable cards"
    )
    seed.add_argument("action", choices=["list", "add", "show", "story", "note", "card", "export"])
    seed.add_argument("args", nargs="*", help="add: NAME CROP; show/story/note/card: SEED_ID ...; export: NEW_MD_FILE")
    seed.add_argument("--source", default="", help="where the seed came from")
    seed.add_argument("--year", default=None, help="year the seed or story is linked to")
    seed.add_argument("--origin", default="", help="place or family origin")
    seed.add_argument("--keeper", default="", help="person or group keeping the seed")
    seed.add_argument("--traits", default="", help="short traits note")
    seed.add_argument("--story", default="", help="story to save with a new seed")
    seed.add_argument("--title", default="", help="story title")
    seed.add_argument("--body", default="", help="story body or grow note")
    seed.add_argument("--told-by", default="", help="who told the story")
    seed.add_argument("--on", default="", help="date YYYY-MM-DD for a story")
    seed.add_argument("--outcome", default="", help="grow note outcome")
    seed.add_argument("--json", action="store_true")
    add_common(seed, include_verify=False)

    shop = subparsers.add_parser(
        "workshop-planner", help="Workshop Project Planner: salvage-first materials, new-part reasons, and safe steps"
    )
    shop.add_argument("action", choices=["list", "create", "add-material", "add-step", "have", "need", "done", "reopen", "plan"])
    shop.add_argument("args", nargs="*", help="create: NAME; add-material: PROJECT NAME; add-step: PROJECT TEXT; have/need/done/reopen: PROJECT ID; plan: PROJECT")
    shop.add_argument("--goal", default="", help="short project goal")
    shop.add_argument("--safety-card", default="", help="safety card id for the project or step")
    shop.add_argument("--quantity", default=1, help="material quantity")
    shop.add_argument("--unit", default="pcs", help="unit such as pcs, ft, or L")
    shop.add_argument("--source", default="scavenged", help="scavenged, scrap, reused, or new")
    shop.add_argument("--why-new", default="", help="required reason when source is new")
    shop.add_argument("--notes", default="", help="material note")
    shop.add_argument("--json", action="store_true")
    add_common(shop, include_verify=False)

    radio = subparsers.add_parser(
        "radio-station-kit", help="Community Radio Station Kit: licence plan, current-law checks, and legal-awareness checklist"
    )
    radio.add_argument("action", choices=["status", "plan", "licence", "law-check"])
    radio.add_argument("args", nargs="*", help="plan: STATION_NAME; licence: STATUS; law-check: optional SOURCE URL")
    radio.add_argument("--country", default="", help="country for the station")
    radio.add_argument("--region", default="", help="state, province, or local area")
    radio.add_argument("--regulator", default="", help="radio regulator name")
    radio.add_argument("--license-status", default="unknown", help="unknown, pending, licensed, or unlicensed_allowed")
    radio.add_argument("--reference", default="", help="licence number, rule, or written permission reference")
    radio.add_argument("--call-sign", default="", help="station call sign if assigned")
    radio.add_argument("--frequency", default="", help="planned or licensed frequency")
    radio.add_argument("--power", default="", help="planned or licensed power")
    radio.add_argument("--source", default="", help="law-check: official source name")
    radio.add_argument("--url", default="", help="law-check: https link to current official rules")
    radio.add_argument("--checked-on", default="", help="law-check: date YYYY-MM-DD you read the rules")
    radio.add_argument("--notes", default="", help="law-check: what you confirmed")
    radio.add_argument("--confirmed-current", action="store_true", help="confirm you checked the current official rules")
    radio.add_argument("--as-of", default="", help="optional date for status")
    radio.add_argument("--json", action="store_true")
    add_common(radio, include_verify=False)

    water = subparsers.add_parser(
        "water-rules", help="Water Rights & Rules Explainer: topics, questions, and checking current law"
    )
    water.add_argument("action", choices=["topics", "explain", "plan", "record-check", "status"])
    water.add_argument("args", nargs="*", help="explain: TOPIC")
    water.add_argument("--topic", default="", help="water topic id")
    water.add_argument("--jurisdiction", default="", help="country, state, county, tribal area, or town")
    water.add_argument("--source-type", default="", help="rainwater_harvesting, well_and_groundwater, surface_water, greywater, or storage_tanks")
    water.add_argument("--use", default="", help="planned water use")
    water.add_argument("--source", default="", help="record-check: official source name")
    water.add_argument("--url", default="", help="record-check: https link to current official rules")
    water.add_argument("--checked-on", default="", help="record-check: date YYYY-MM-DD you read the rules")
    water.add_argument("--notes", default="", help="record-check: what you confirmed")
    water.add_argument("--confirmed-current", action="store_true", help="confirm you checked the current law")
    water.add_argument("--as-of", default="", help="optional date for status")
    water.add_argument("--json", action="store_true")
    add_common(water, include_verify=False)

    machine = subparsers.add_parser(
        "machine-first-aid", help="Scavenger's First Aid for Machines: conservative triage and temporary-repair risk labels"
    )
    machine.add_argument("action", choices=["symptoms", "triage", "labels", "label", "check", "retire"])
    machine.add_argument("args", nargs="*", help="triage: SYMPTOM; label: MACHINE REPAIR; retire: LABEL_ID")
    machine.add_argument("--hazards", default="", help="comma list: electrical, fuel, rotating, pressure, lifting, brake, structural, hot, sharp, none")
    machine.add_argument("--review-on", default="", help="date YYYY-MM-DD to review or replace the temporary repair (within 90 days)")
    machine.add_argument("--performed-by", default="", help="who did the temporary repair")
    machine.add_argument("--date", default="", help="repair date YYYY-MM-DD (default today)")
    machine.add_argument("--use-limit", default="", help="plain limit printed on the label")
    machine.add_argument("--stop-condition", default="", help="stop condition printed on the label")
    machine.add_argument("--note", default="", help="retire note")
    machine.add_argument("--as-of", default="", help="optional date for label check")
    machine.add_argument("--json", action="store_true")
    add_common(machine, include_verify=False)

    archive = subparsers.add_parser(
        "decade-archive", help="Decade Archive: SHA-256 baseline, read-only verify, copies, and preservation checklist"
    )
    archive.add_argument("action", choices=["baseline", "verify", "add-copy", "status"])
    archive.add_argument("args", nargs="*", help="baseline: SOURCE_FOLDER; verify: ARCHIVE_ID; add-copy: ARCHIVE_ID")
    archive.add_argument("--name", default="", help="archive name")
    archive.add_argument("--output", default="", help="baseline: write manifest JSON to a new file")
    archive.add_argument("--source", default="", help="verify: optional alternate folder to check")
    archive.add_argument("--location", default="", help="add-copy: where the copy is kept")
    archive.add_argument("--media", default="", help="add-copy: media kind, e.g. usb, external_disk, optical, offsite_safe")
    archive.add_argument("--verified-on", default="", help="add-copy: date YYYY-MM-DD you checked the copy")
    archive.add_argument("--as-of", default="", help="optional date for status")
    archive.add_argument("--json", action="store_true")
    add_common(archive, include_verify=False)


def cmd_vehicle_dwelling(args: Any) -> int:
    root = _workspace(args)
    try:
        if args.action == "checklist":
            items = vehicle_dwelling.checklist()
            _print(args, items, ["Vehicle dwelling checklist:"] + ["  - " + item for item in items])
            return 0
        if args.action == "status":
            report = vehicle_dwelling.status(root)
            _print(args, report, vehicle_dwelling.format_status(report))
            return 0
        report = vehicle_dwelling.assess(
            vehicle=args.vehicle,
            cook_fuel=args.cook_fuel,
            heat_fuel=args.heat_fuel,
            windows_sealed=bool(args.windows_sealed),
            vent_open=bool(args.vent_open),
            co_alarm=bool(args.co_alarm),
            engine_running=bool(args.engine_running),
            location_type=args.location_type,
            local_rules_checked=bool(args.local_rules_checked),
            workspace=root,
        )
        _print(args, report, vehicle_dwelling.format_assessment(report))
        return 0
    except (Round14Error, ValueError) as exc:
        return _fail("Vehicle Dwelling Safety", exc, args.json)


def _evac_template_lines(data: Dict[str, Any]) -> List[str]:
    lines = ["Flood & Fire Evacuation drill templates:"]
    for template in data["drills"]:
        lines.append(f"  {template['kind']}: {template['label']} - {template['target']}")
        for index, step in enumerate(template["steps"], 1):
            lines.append(f"     {index}. [{step['id']}] {step['title']} (~{step['minutes']} min)")
    return lines


def cmd_evac_drills(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "templates":
            kind = args.kind or (positional[0] if positional else "")
            if kind:
                template = evac_drills.templates(kind)
                data = {"drills": [template]}
                lines = ["Flood & Fire Evacuation drill template:"]
                lines.append(f"  {template['kind']}: {template['label']} - {template['target']}")
                for index, step in enumerate(template["steps"], 1):
                    lines.append(f"     {index}. [{step['id']}] {step['title']} (~{step['minutes']} min): {step['detail']}")
            else:
                data = evac_drills.templates()
                lines = _evac_template_lines(data)
            _print(args, data, lines)
            return 0
        if action == "script":
            kind = args.kind or (positional[0] if positional else "")
            if not kind:
                raise Round14Error("give a drill kind: offgrid evac-drills script fire|flood")
            data = evac_drills.script(kind)
            _print(args, data, evac_drills.format_script(data))
            return 0
        if action == "plan":
            kind = args.kind or (positional[0] if positional else "")
            meeting = args.meeting_place or (positional[1] if len(positional) > 1 else "")
            result = evac_drills.plan(root, kind, meeting_place=meeting, routes=args.routes, notes=args.notes)
            _print(args, result, [result["message"]])
            return 0
        if action == "start":
            kind = args.kind or (positional[0] if positional else "")
            result = evac_drills.start(root, kind)
            lines = [result["message"]]
            if result.get("missing_plan_warning"):
                lines.append("Warning: " + result["missing_plan_warning"])
            for index, step in enumerate(result["steps"], 1):
                lines.append(f"  {index}. [{step['id']}] {step['title']} (~{step['minutes']} min): {step['detail']}")
            lines.append("Mark each step: offgrid evac-drills step " + result["drill"]["id"] + " STEP_ID")
            lines.extend(safety_cards.format_card(result["safety"]))
            _print(args, result, lines)
            return 0
        if action == "step":
            if len(positional) < 2:
                raise Round14Error("give DRILL_ID and STEP_ID: offgrid evac-drills step drill-1 alarm")
            result = evac_drills.mark_step(root, positional[0], positional[1])
            _print(args, result, [result["message"]])
            return 0
        if action == "complete":
            if not positional:
                raise Round14Error("give DRILL_ID: offgrid evac-drills complete drill-1 --minutes 3")
            result = evac_drills.complete(root, positional[0], minutes=args.minutes, notes=args.notes)
            _print(args, result, [result["message"], "Recorded elapsed minutes: " + str(result["drill"]["elapsed_minutes"])])
            return 0
        if action == "status":
            report = evac_drills.status(root, now=_as_of(args))
            _print(args, report, evac_drills.format_status(report))
            return 0
    except (Round14Error, ValueError) as exc:
        return _fail("Flood & Fire Evacuation Drills", exc, args.json)
    return 2


def cmd_solar_cooking(args: Any) -> int:
    try:
        report = solar_cooking.assess(
            food=args.food,
            cooker=args.cooker,
            sun_hours=args.sun_hours,
            ambient_f=args.ambient_f,
            wind=args.wind,
            load=args.load,
            measured_temp_f=args.measured_temp,
            start_temp_f=args.start_temp,
            keep_cold=not bool(args.no_keep_cold),
        )
        _print(args, report, solar_cooking.format_plan(report))
        return 0
    except (Round14Error, ValueError) as exc:
        return _fail("Solar Cooking Planner", exc, args.json)


def cmd_mesh_health_map(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "status":
            report = mesh_health_map.status(root)
            _print(args, report, mesh_health_map.format_status(report))
            return 0
        if action == "enable":
            result = mesh_health_map.enable(root, consent=bool(args.consent), grid_degrees=args.grid_degrees)
            _print(args, result, [result["message"]])
            return 0
        if action == "disable":
            result = mesh_health_map.disable(root)
            _print(args, result, [result["message"]])
            return 0
        if action == "record":
            if args.lat in (None, "") or args.lon in (None, ""):
                raise Round14Error("give --lat and --lon; they are rounded to a coarse cell at once")
            result = mesh_health_map.record_node(
                root, lat=args.lat, lon=args.lon, signal=args.signal, battery_pct=args.battery, recency=args.recency
            )
            _print(args, result, [result["message"], f"  Cell: {result['cell']}  |  Signal: {result['signal']}  |  Battery bucket: {result['battery_bucket'] or 'not recorded'}"])
            return 0
        if action == "bulletin":
            data = mesh_health_map.bulletin(root)
            _print(args, data, mesh_health_map.format_bulletin(data))
            return 0
        if action == "receive":
            if not positional:
                raise Round14Error("give a blurred map JSON file: offgrid mesh-health-map receive FILE")
            payload = Path(positional[0]).expanduser().read_text(encoding="utf-8")
            result = mesh_health_map.receive_bulletin(root, payload)
            _print(args, result, [result["message"], "  " + result["note"]])
            return 0
        if action == "map":
            if not positional:
                raise Round14Error("give a NEW html output file: offgrid mesh-health-map map ~/Desktop/mesh-map.html")
            result = mesh_health_map.export_map(root, positional[0])
            _print(args, result, [result["message"], "  Blurred: yes. No exact coordinates are shown or sent."])
            return 0
    except (Round14Error, mesh_health_map.HealthMapError, ValueError, OSError) as exc:
        return _fail("Community Mesh Health Map", exc, args.json)
    return 2


def cmd_seed_stories(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "list":
            rows = seed_stories.list_seeds(root)
            _print(args, rows, seed_stories.format_list(rows))
            return 0
        if action == "add":
            if len(positional) < 2:
                raise Round14Error("give NAME and CROP: offgrid seed-stories add \"Cherokee Purple\" \"Tomato\" --source \"...\"")
            result = seed_stories.add_seed(
                root, positional[0], positional[1], source=args.source, year=args.year, origin=args.origin,
                keeper=args.keeper, traits=args.traits, story=args.story,
            )
            _print(args, result, [result["message"]])
            return 0
        if action in ("show", "card"):
            if not positional:
                raise Round14Error("give SEED_ID")
            if action == "show":
                detail = seed_stories.seed_detail(root, positional[0])
                _print(args, detail, seed_stories.format_detail(detail))
            else:
                card = seed_stories.card_text(root, positional[0])
                _print(args, card, [card["text"]])
            return 0
        if action == "story":
            title_flag = str(getattr(args, "title", "") or "").strip()
            title = title_flag or (positional[1] if len(positional) > 1 else "")
            body = " ".join(positional[2:]) if len(positional) > 2 else str(getattr(args, "body", "") or "")
            if not positional or not title:
                raise Round14Error("give SEED_ID and TITLE (or use --title --body): offgrid seed-stories story SEED_ID TITLE BODY")
            result = seed_stories.add_story(root, positional[0], title, body, told_by=args.told_by, on=args.on or None)
            _print(args, result, [result["message"]])
            return 0
        if action == "note":
            if len(positional) < 3 and not (len(positional) >= 2 and args.body):
                raise Round14Error("give SEED_ID, YEAR, and NOTE: offgrid seed-stories note SEED_ID 2026 \"Good crop\"")
            seed_id = positional[0]
            year = positional[1]
            note = " ".join(positional[2:]) if len(positional) > 2 else args.body
            result = seed_stories.add_note(root, seed_id, year, note, outcome=args.outcome)
            _print(args, result, [result["message"]])
            return 0
        if action == "export":
            if not positional:
                raise Round14Error("give a NEW markdown file: offgrid seed-stories export ~/Desktop/seed-cards.md")
            result = seed_stories.export_cards(root, positional[0])
            _print(args, result, [result["message"]])
            return 0
    except (Round14Error, seed_stories.SeedError, ValueError, OSError) as exc:
        return _fail("Heritage Seed Story Keeper", exc, args.json)
    return 2


def cmd_workshop_planner(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "list":
            report = workshop_planner.status(root)
            _print(args, report, workshop_planner.format_status(report))
            return 0
        if action == "create":
            if not positional:
                raise Round14Error("give the project name: offgrid workshop-planner create \"Shelf\" --goal \"...\"")
            result = workshop_planner.create_project(root, " ".join(positional), goal=args.goal, safety_card=args.safety_card)
            _print(args, result, [result["message"]])
            return 0
        if action == "add-material":
            if len(positional) < 2:
                raise Round14Error("give PROJECT_ID and material NAME: offgrid workshop-planner add-material project-1 \"Shelf board\" --quantity 2")
            result = workshop_planner.add_material(
                root, positional[0], " ".join(positional[1:]), quantity=args.quantity, unit=args.unit,
                source=args.source, why_new=args.why_new, notes=args.notes,
            )
            _print(args, result, [result["message"]])
            return 0
        if action == "add-step":
            if len(positional) < 2:
                raise Round14Error("give PROJECT_ID and step TEXT")
            result = workshop_planner.add_step(root, positional[0], " ".join(positional[1:]), safety_card=args.safety_card)
            _print(args, result, [result["message"]])
            return 0
        if action in ("have", "need"):
            if len(positional) < 2:
                raise Round14Error("give PROJECT_ID and MATERIAL_ID")
            result = workshop_planner.mark_material(root, positional[0], positional[1], have=action == "have")
            _print(args, result, [result["message"]])
            return 0
        if action in ("done", "reopen"):
            if len(positional) < 2:
                raise Round14Error("give PROJECT_ID and STEP_ID")
            result = workshop_planner.complete_step(root, positional[0], positional[1], done=action == "done")
            _print(args, result, [result["message"]])
            return 0
        if action == "plan":
            if not positional:
                raise Round14Error("give PROJECT_ID: offgrid workshop-planner plan project-1")
            report = workshop_planner.plan(root, positional[0])
            _print(args, report, workshop_planner.format_plan(report))
            return 0
    except (Round14Error, workshop_planner.WorkshopError, ValueError) as exc:
        return _fail("Workshop Project Planner", exc, args.json)
    return 2


def cmd_radio_station_kit(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "status":
            report = radio_station_kit.readiness(root, now=_as_of(args))
            _print(args, report, radio_station_kit.format_readiness(report))
            return 0
        if action == "plan":
            if not positional:
                raise Round14Error("give the station name: offgrid radio-station-kit plan \"Ridge Radio\" --country \"...\"")
            result = radio_station_kit.plan(
                root, " ".join(positional), country=args.country, region=args.region, regulator=args.regulator,
                license_status=args.license_status, reference=args.reference, call_sign=args.call_sign,
                frequency=args.frequency, power=args.power,
            )
            lines = [result["message"], "Checklist:"] + ["  - " + item for item in result["checklist"]]
            _print(args, result, lines)
            return 0
        if action == "licence":
            status = positional[0] if positional else args.license_status
            result = radio_station_kit.set_license(root, status, reference=args.reference, call_sign=args.call_sign)
            _print(args, result, [result["message"]])
            return 0
        if action == "law-check":
            source = args.source or (positional[0] if positional else "")
            url = args.url or (positional[1] if len(positional) > 1 else "")
            result = radio_station_kit.add_law_check(
                root, source, url, args.checked_on, notes=args.notes,
                confirmed_current=bool(args.confirmed_current), now=_as_of(args),
            )
            _print(args, result, [result["message"]])
            return 0
    except (Round14Error, radio_station_kit.RadioKitError, ValueError) as exc:
        return _fail("Community Radio Station Kit", exc, args.json)
    return 2


def cmd_water_rules(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "topics":
            rows = water_rules.topics()
            lines = ["Water rights and rules topics:"] + [f"  {row['id']}: {row['label']} - {row['plain']}" for row in rows]
            _print(args, rows, lines)
            return 0
        if action == "explain":
            topic = args.topic or (positional[0] if positional else "")
            if not topic:
                raise Round14Error("give a topic id (see: offgrid water-rules topics)")
            report = water_rules.explain(topic)
            _print(args, report, water_rules.format_explain(report))
            return 0
        if action == "plan":
            result = water_rules.plan(root, args.jurisdiction, args.source_type, use=args.use)
            _print(args, result, [result["message"]])
            return 0
        if action == "record-check":
            source = args.source or (positional[0] if positional else "")
            url = args.url or (positional[1] if len(positional) > 1 else "")
            result = water_rules.record_check(
                root, source, url, args.checked_on, notes=args.notes, topic=args.topic,
                confirmed_current=bool(args.confirmed_current), now=_as_of(args),
            )
            _print(args, result, [result["message"]])
            return 0
        if action == "status":
            report = water_rules.status(root, now=_as_of(args))
            _print(args, report, water_rules.format_status(report))
            return 0
    except (Round14Error, ValueError) as exc:
        return _fail("Water Rights & Rules Explainer", exc, args.json)
    return 2


def cmd_machine_first_aid(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "symptoms":
            rows = sorted(machine_first_aid.TRIAGE)
            lines = ["Machine first aid symptoms:"] + [f"  {key}: {machine_first_aid.TRIAGE[key]['decision']} - {machine_first_aid.TRIAGE[key]['reason']}" for key in rows]
            _print(args, rows, lines)
            return 0
        if action == "triage":
            if not positional:
                raise Round14Error("give a symptom: offgrid machine-first-aid triage fuel_smell")
            report = machine_first_aid.triage(positional[0])
            _print(args, report, machine_first_aid.format_triage(report))
            return 0
        if action == "labels":
            rows = machine_first_aid.list_labels(root)
            _print(args, rows, machine_first_aid.format_labels(rows))
            return 0
        if action == "label":
            if len(positional) < 2:
                raise Round14Error("give MACHINE and REPAIR: offgrid machine-first-aid label \"Generator\" \"Taped fuel hose\" --hazards fuel --review-on YYYY-MM-DD")
            result = machine_first_aid.add_label(
                root, positional[0], " ".join(positional[1:]), hazards=_comma(args.hazards),
                review_on=args.review_on, performed_by=args.performed_by, date=args.date or None,
                use_limit=args.use_limit, stop_condition=args.stop_condition, now=_as_of(args),
            )
            lines = [result["message"], result["label"]["label_text"]]
            for card in result["safety"]:
                lines.extend(safety_cards.format_card(card))
            _print(args, result, lines)
            return 0
        if action == "check":
            report = machine_first_aid.check_labels(root, now=_as_of(args))
            _print(args, report, machine_first_aid.format_check(report))
            return 0
        if action == "retire":
            if not positional:
                raise Round14Error("give LABEL_ID: offgrid machine-first-aid retire repair-1 --note \"Permanent part fitted\"")
            result = machine_first_aid.retire_label(root, positional[0], note=args.note)
            _print(args, result, [result["message"]])
            return 0
    except (Round14Error, ValueError) as exc:
        return _fail("Scavenger's First Aid for Machines", exc, args.json)
    return 2


def cmd_decade_archive(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "baseline":
            if not positional:
                raise Round14Error("give SOURCE_FOLDER: offgrid decade-archive baseline /path/to/photos --name \"Family photos\"")
            result = decade_archive.baseline(root, positional[0], name=args.name, output=args.output)
            lines = [result["message"]]
            if result.get("manifest_file"):
                lines.append("Manifest copied to: " + result["manifest_file"])
            lines.append("  " + result["note"])
            _print(args, result, lines)
            return 0
        if action == "verify":
            if not positional:
                raise Round14Error("give ARCHIVE_ID: offgrid decade-archive verify archive-1")
            report = decade_archive.verify(root, positional[0], source_dir=args.source)
            _print(args, report, decade_archive.format_verify(report))
            return 0 if report["ok"] else 1
        if action == "add-copy":
            if not positional:
                raise Round14Error("give ARCHIVE_ID and --location --media")
            result = decade_archive.add_copy(
                root, positional[0], location=args.location, media=args.media,
                verified_on=args.verified_on or None, now=_as_of(args),
            )
            _print(args, result, [result["message"], "  " + result["note"]])
            return 0
        if action == "status":
            report = decade_archive.status(root, now=_as_of(args))
            _print(args, report, decade_archive.format_status(report))
            return 0
    except (Round14Error, decade_archive.ArchiveError, ValueError) as exc:
        return _fail("Decade Archive", exc, args.json)
    return 2


HANDLERS = {
    "vehicle-dwelling": cmd_vehicle_dwelling,
    "evac-drills": cmd_evac_drills,
    "solar-cooking": cmd_solar_cooking,
    "mesh-health-map": cmd_mesh_health_map,
    "seed-stories": cmd_seed_stories,
    "workshop-planner": cmd_workshop_planner,
    "radio-station-kit": cmd_radio_station_kit,
    "water-rules": cmd_water_rules,
    "machine-first-aid": cmd_machine_first_aid,
    "decade-archive": cmd_decade_archive,
}
