"""CLI parsers and handlers for the round twelve follow-ups."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import (
    annual_audit,
    dust_storm_guardian,
    elder_fall_watch,
    fishing_foraging_log,
    microgrid_fairness,
    rainwater_quality,
    round12_common,
    seed_vault,
    story_lesson,
    vehicle_escape_coach,
    workshop_air_guard,
)
from .round12_common import Round12Error


def _workspace(args: Any) -> Path:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser().resolve()
    if not root.is_dir():
        raise Round12Error(f"workspace does not exist: {root}")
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
    return round12_common.parse_datetime(value, "as of")


def _comma_list(value: Any) -> List[str]:
    text = str(value or "").strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def _usage_map(value: Any) -> Dict[str, Any]:
    text = str(value or "").strip()
    if not text:
        raise Round12Error("usage is required, for example: --usage \"Sam=30,Joe=20\"")
    result: Dict[str, Any] = {}
    for part in text.split(","):
        chunk = part.strip()
        if not chunk:
            continue
        if "=" not in chunk:
            raise Round12Error("usage must look like NAME=KWH pairs separated by commas, for example: \"Sam=30,Joe=20\"")
        name, amount = chunk.split("=", 1)
        result[name.strip()] = amount.strip()
    if not result:
        raise Round12Error("usage is required, for example: --usage \"Sam=30,Joe=20\"")
    return result


def add_parsers(subparsers: Any, add_common: Any) -> None:
    fall = subparsers.add_parser("elder-fall-watch", help="Elder Fall Watch: privacy-first check-ins and fall events, no private-space cameras")
    fall.add_argument("action", choices=["configure", "revoke", "check-in", "event", "resolve", "watch", "status", "history"], nargs="?", default="status")
    fall.add_argument("args", nargs="*", help="configure: PERSON; event: KIND; resolve: EVENT_ID")
    fall.add_argument("--person", default="", help="configure: person name")
    fall.add_argument("--consent", action="store_true", help="configure: confirm the monitored person gave explicit consent")
    fall.add_argument("--interval-hours", default=12, help="configure: expected check-in interval in hours (1-168)")
    fall.add_argument("--sensors", default="", help="configure: comma list of non-camera sensors (bed_pressure,chair_pressure,floor_mat,wearable_button,door_contact,living_room_motion)")
    fall.add_argument("--placement", action="append", default=[], help="configure: SENSOR=ROOM placement; cameras are refused anywhere")
    fall.add_argument("--at", default="", help="check-in: ISO date/time of the check-in (default now)")
    fall.add_argument("--kind", default="", help="event: fall, button_press, no_motion, or help_request (default fall)")
    fall.add_argument("--event-id", default="", help="resolve: event id")
    fall.add_argument("--resolution", default="", help="resolve: what happened and what was done")
    fall.add_argument("--note", default="", help="check-in or event note")
    fall.add_argument("--as-of", default="", help="optional date or ISO time for watch/status")
    fall.add_argument("--json", action="store_true")
    add_common(fall, include_verify=False)

    micro = subparsers.add_parser("microgrid-fairness", help="Microgrid Fairness Engine: shared solar metering and fair allocation")
    micro.add_argument("action", choices=["new", "use", "add-member", "record", "statement", "status", "list"])
    micro.add_argument("args", nargs="*", help="new: NAME; use: GRID_ID_OR_NAME; add-member: NAME; record/statement: YYYY-MM")
    micro.add_argument("--name", default="", help="microgrid or member name")
    micro.add_argument("--rule", default="equal", help="new: equal, shares, usage, or contribution")
    micro.add_argument("--reserve-pct", default=0, help="new: percent of the pool kept in reserve (0-50)")
    micro.add_argument("--share", default=1, help="add-member: agreed share weight")
    micro.add_argument("--contributed-kwh", default=0, help="add-member: recorded contribution in kWh")
    micro.add_argument("--produced-kwh", default=None, help="record: shared solar production in kWh")
    micro.add_argument("--grid-import-kwh", default=0, help="record: grid import in kWh")
    micro.add_argument("--grid-export-kwh", default=0, help="record: grid export in kWh")
    micro.add_argument("--usage", default="", help="record: comma list NAME=KWH for every member")
    micro.add_argument("--month", default="", help="record/statement: YYYY-MM")
    micro.add_argument("--json", action="store_true")
    add_common(micro, include_verify=False)

    audit = subparsers.add_parser("annual-audit", help="Annual System Audit: yearly backups, batteries, sensors, skills, and legacy checks")
    audit.add_argument("action", choices=["start", "done", "status", "history"], nargs="?", default="status")
    audit.add_argument("args", nargs="*", help="start: YEAR; done: ITEM_ID")
    audit.add_argument("--year", default=None, help="start: audit year")
    audit.add_argument("--item", default="", help="done: checklist item id")
    audit.add_argument("--note", default="", help="done: short note about what you checked")
    audit.add_argument("--as-of", default="", help="optional date or ISO time for status")
    audit.add_argument("--json", action="store_true")
    add_common(audit, include_verify=False)

    dust = subparsers.add_parser("dust-storm", help="Dust Storm Guardian: local dust-storm trend warning and readiness, not an official warning")
    dust.add_argument("action", choices=["configure", "record", "watch", "status", "history"])
    dust.add_argument("args", nargs="*", help="configure: LOCATION")
    dust.add_argument("--location", default="", help="configure: short place name")
    dust.add_argument("--watch-vis", default=3.0, help="configure/watch limit in miles")
    dust.add_argument("--warning-vis", default=1.0, help="warning limit in miles")
    dust.add_argument("--danger-vis", default=0.25, help="danger limit in miles")
    dust.add_argument("--wind-warning", default=55.0, help="warning wind limit in mph")
    dust.add_argument("--sealed-room-ready", action="store_true", help="configure: you have a sealed-room plan ready")
    dust.add_argument("--visibility-mi", default=None, help="record: visibility in miles")
    dust.add_argument("--wind-mph", default=None, help="record: wind in mph (optional)")
    dust.add_argument("--pm25", default=None, help="record: PM2.5 reading (optional)")
    dust.add_argument("--observed-at", default="", help="record: ISO date/time (default now)")
    dust.add_argument("--notes", default="", help="short note")
    dust.add_argument("--as-of", default="", help="optional date or ISO time for watch/status")
    dust.add_argument("--json", action="store_true")
    add_common(dust, include_verify=False)

    vault = subparsers.add_parser("seed-vault", help="Community Seed Vault: local seed lots, viability tests, and safe sharing checks")
    vault.add_argument("action", choices=["add-lot", "test", "withdraw", "list", "status"])
    vault.add_argument("args", nargs="*", help="add-lot: NAME CROP; test/withdraw: LOT_ID")
    vault.add_argument("--name", default="", help="add-lot: lot name")
    vault.add_argument("--crop", default="", help="add-lot: crop name")
    vault.add_argument("--quantity", default=None, help="add-lot/withdraw: amount")
    vault.add_argument("--unit", default="packets", help="add-lot: packets, grams, or seeds")
    vault.add_argument("--owner", default="", help="add-lot: owner name")
    vault.add_argument("--shareable", action="store_true", help="add-lot: may be shared under local rules")
    vault.add_argument("--treated", action="store_true", help="add-lot: treated seed (never shareable)")
    vault.add_argument("--moisture", default=None, help="add-lot: moisture percent (optional)")
    vault.add_argument("--stored-on", default="", help="add-lot: stored date YYYY-MM-DD")
    vault.add_argument("--location", default="", help="add-lot: storage location")
    vault.add_argument("--lot", default="", help="lot id such as lot-1")
    vault.add_argument("--germinated", default=None, help="test: number of seeds that germinated")
    vault.add_argument("--tested", default=None, help="test: number of seeds tested")
    vault.add_argument("--tested-on", default="", help="test: date YYYY-MM-DD (default today)")
    vault.add_argument("--for-sharing", action="store_true", help="withdraw: for sharing (needs current rule check and shareable, untreated lot)")
    vault.add_argument("--rule-checked-on", default="", help="withdraw: date you checked current local seed-sharing rules")
    vault.add_argument("--rule-source", default="", help="withdraw: https source for the local rules check")
    vault.add_argument("--recipient", default="", help="withdraw: person receiving shared seed (optional)")
    vault.add_argument("--note", default="", help="test note")
    vault.add_argument("--as-of", default="", help="optional date or ISO time for list/status")
    vault.add_argument("--json", action="store_true")
    add_common(vault, include_verify=False)

    rain = subparsers.add_parser("rainwater-quality", help="Roof Rainwater Quality Tester: local screen of test results, never certifies drinking water")
    rain.add_argument("action", choices=["assess", "history", "status"], nargs="?", default="status")
    rain.add_argument("args", nargs="*")
    rain.add_argument("--roof", default="", help="assess: metal, tile, concrete, asphalt_shingle, wood_shingle, or unknown")
    rain.add_argument("--first-flush", action="store_true", help="assess: a first-flush diverter was in use")
    rain.add_argument("--lab-verified", action="store_true", help="assess: results come from a certified lab")
    rain.add_argument("--e-coli-detected", action="store_true", help="assess: E. coli was detected")
    rain.add_argument("--coliform-detected", action="store_true", help="assess: total coliform was detected")
    rain.add_argument("--turbidity", default=None, help="assess: turbidity in NTU")
    rain.add_argument("--ph", default=None, help="assess: pH")
    rain.add_argument("--lead", default=None, help="assess: lead in ppb")
    rain.add_argument("--nitrate", default=None, help="assess: nitrate in mg/L")
    rain.add_argument("--sampled-on", default="", help="assess: sample date YYYY-MM-DD")
    rain.add_argument("--notes", default="", help="short note")
    rain.add_argument("--json", action="store_true")
    add_common(rain, include_verify=False)

    air = subparsers.add_parser("workshop-air", help="Workshop Dust & Fume Guard: local ventilation and PPE screen")
    air.add_argument("action", choices=["assess", "history", "status"], nargs="?", default="status")
    air.add_argument("args", nargs="*", help="assess: ACTIVITY")
    air.add_argument("--activity", default="", help="assess: sanding_wood, cutting_wood, grinding_metal, welding, painting_solvent, spray_paint, gluing_epoxy, mixing_cleaners")
    air.add_argument("--ventilation", default="none", help="none, open_door, fan_window, local_exhaust, or outdoor")
    air.add_argument("--ppe", default="none", help="none, dust_mask, n95, or respirator")
    air.add_argument("--enclosed", action="store_true", help="assess: small or enclosed space")
    air.add_argument("--json", action="store_true")
    add_common(air, include_verify=False)

    harvest = subparsers.add_parser("fishing-foraging", help="Fishing & Foraging Log: local harvest notes with local-rules awareness")
    harvest.add_argument("action", choices=["check-rules", "log", "list", "status"])
    harvest.add_argument("args", nargs="*", help="check-rules: LOCATION; log: KIND SPECIES LOCATION")
    harvest.add_argument("--location", default="", help="place name")
    harvest.add_argument("--source-url", default="", help="check-rules: https source for the current local rules")
    harvest.add_argument("--checked-on", default="", help="check-rules: date you checked the rules YYYY-MM-DD")
    harvest.add_argument("--kind", default="", help="fish, foraging, or both (check-rules); fish or foraging (log)")
    harvest.add_argument("--species", default="", help="log: species name")
    harvest.add_argument("--count", default=1, help="log: number kept or released")
    harvest.add_argument("--release", action="store_true", help="log: caught and released, not kept")
    harvest.add_argument("--confident-id", action="store_true", help="log: you are certain of the wild plant or fungus identity (needed for kept foraging)")
    harvest.add_argument("--harvested-on", default="", help="log: harvest date YYYY-MM-DD")
    harvest.add_argument("--note", default="", help="short note")
    harvest.add_argument("--notes", default="", help="short note")
    harvest.add_argument("--json", action="store_true")
    add_common(harvest, include_verify=False)

    escape = subparsers.add_parser("vehicle-escape", help="Vehicle Escape & Recovery Coach: safe winch and jacking steps")
    escape.add_argument("action", choices=["plan", "history", "status"], nargs="?", default="status")
    escape.add_argument("args", nargs="*", help="plan: SITUATION")
    escape.add_argument("--situation", default="", help="plan: stuck, high_center, flat_tire, water, or buried")
    escape.add_argument("--vehicle", default="car", help="car, van, rv, truck, or other")
    escape.add_argument("--surface", default="", help="sand, mud, snow, rock, gravel, road, or water (default depends on situation)")
    escape.add_argument("--alone", action="store_true", help="plan: you are alone")
    escape.add_argument("--winch", action="store_true", help="plan: you plan to use a winch")
    escape.add_argument("--safety-ack", action="store_true", help="plan: confirm the safety gate (rated points, no one under a jack-only vehicle, no moving water)")
    escape.add_argument("--json", action="store_true")
    add_common(escape, include_verify=False)

    lesson = subparsers.add_parser("story-lesson", help="Story-to-Lesson Converter: local lesson draft with a named safety review")
    lesson.add_argument("action", choices=["draft", "revise", "review", "list", "show", "export", "status"], nargs="?", default="status")
    lesson.add_argument("args", nargs="*", help="draft: STORY_TITLE [TEXT]; revise: LESSON_ID TEXT; review/show/export: LESSON_ID")
    lesson.add_argument("--story-title", default="", help="draft: story title")
    lesson.add_argument("--story-text", default="", help="draft/revise: story text")
    lesson.add_argument("--told-by", default="", help="draft: who told the story")
    lesson.add_argument("--lesson-title", default="", help="draft: lesson title")
    lesson.add_argument("--reviewer", default="", help="review: reviewer name")
    lesson.add_argument("--approve", action="store_true", help="review: approve the lesson")
    lesson.add_argument("--safety-card-ack", action="store_true", help="review: confirm the matching safety cards were reviewed")
    lesson.add_argument("--notes", default="", help="review: review notes")
    lesson.add_argument("--output", default="", help="export: new Markdown file path (never overwrites)")
    lesson.add_argument("--json", action="store_true")
    add_common(lesson, include_verify=False)


def cmd_elder_fall_watch(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "configure":
            person = args.person or (positional[0] if positional else "")
            sensors = _comma_list(args.sensors) or None
            result = elder_fall_watch.configure(
                root, person, consent=bool(args.consent), checkin_interval_hours=args.interval_hours,
                sensors=sensors, placements=args.placement, now=_as_of(args),
            )
            _print(args, result, [result["message"], result["note"]] + elder_fall_watch.format_status(elder_fall_watch.status(root)))
            return 0
        if action == "revoke":
            result = elder_fall_watch.revoke(root, now=_as_of(args))
            _print(args, result, [result["message"], result["safety"]["stop_line"]])
            return 0
        if action == "check-in":
            result = elder_fall_watch.check_in(root, at=args.at or None, note=args.note, now=_as_of(args))
            _print(args, result, [result["message"]] + elder_fall_watch.format_status(result["evaluation"]))
            return 0
        if action == "event":
            kind = args.kind or (positional[0] if positional else "fall") or "fall"
            result = elder_fall_watch.record_event(root, kind, note=args.note, now=_as_of(args))
            lines = [result["message"], "Do this:"] + ["  - " + step for step in result["steps"]] + [result["theft_protection_note"], result["safety"]["stop_line"]]
            _print(args, result, lines)
            return 0
        if action == "resolve":
            event_id = args.event_id or (positional[0] if positional else "")
            result = elder_fall_watch.resolve_event(root, event_id, note=args.resolution or args.note, now=_as_of(args))
            _print(args, result, [result["message"]])
            return 0
        if action == "watch":
            report = elder_fall_watch.watch(root, now=_as_of(args))
            _print(args, report, elder_fall_watch.format_status(report))
            return 0
        if action == "status":
            report = elder_fall_watch.status(root, now=_as_of(args))
            _print(args, report, elder_fall_watch.format_status(report))
            return 0
        if action == "history":
            report = elder_fall_watch.history(root)
            lines = [f"Fall watch check-ins: {len(report['checkins'])}, events: {len(report['events'])}"]
            for row in report["checkins"]:
                lines.append(f"  {row['id']}: {row['at']}" + (f" ({row['note']})" if row.get("note") else ""))
            for row in report["events"]:
                lines.append(f"  {row['id']}: {row['kind']} at {row['at']} " + ("resolved" if row.get("resolved") else "OPEN"))
            lines.append(report["note"])
            _print(args, report, lines)
            return 0
    except (Round12Error, ValueError, OSError) as exc:
        return _fail("Elder Fall Watch", exc, args.json)
    return 2


def cmd_microgrid_fairness(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "new":
            name = args.name or " ".join(positional).strip()
            result = microgrid_fairness.new_microgrid(root, name, rule=args.rule, reserve_pct=args.reserve_pct)
            _print(args, result, [result["message"], result["note"], result["safety"]["stop_line"]])
            return 0
        if action == "use":
            ref = args.name or (positional[0] if positional else "")
            result = microgrid_fairness.select_microgrid(root, ref)
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "add-member":
            name = args.name or " ".join(positional).strip()
            result = microgrid_fairness.add_member(root, name, share=args.share, contributed_kwh=args.contributed_kwh)
            _print(args, result, [result["message"], result["safety"]["stop_line"]])
            return 0
        if action == "record":
            month = args.month or (positional[0] if positional else "")
            result = microgrid_fairness.record_month(
                root, month, produced_kwh=args.produced_kwh, usage_kwh=_usage_map(args.usage),
                grid_import_kwh=args.grid_import_kwh, grid_export_kwh=args.grid_export_kwh,
            )
            report = microgrid_fairness.statement(root, month)
            _print(args, result, [result["message"]] + microgrid_fairness.format_statement(report))
            return 0
        if action == "statement":
            month = args.month or (positional[0] if positional else "")
            report = microgrid_fairness.statement(root, month)
            _print(args, report, microgrid_fairness.format_statement(report))
            return 0
        if action == "status":
            report = microgrid_fairness.status(root)
            _print(args, report, microgrid_fairness.format_status(report))
            return 0
        if action == "list":
            report = microgrid_fairness.list_microgrids(root)
            lines = ["Microgrid projects:"]
            for row in report["grids"]:
                lines.append(f"  {row['id']}: {row['name']} (rule {row['rule']}, members {row['members']}, months {row['months']})")
            if not report["grids"]:
                lines.append("  None yet. Run: offgrid microgrid-fairness new \"Camp solar\" --rule equal")
            lines.append(report["note"])
            _print(args, report, lines)
            return 0
    except (Round12Error, ValueError, OSError) as exc:
        return _fail("Microgrid Fairness Engine", exc, args.json)
    return 2


def cmd_annual_audit(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "start":
            year = args.year if args.year is not None else (positional[0] if positional else "")
            result = annual_audit.start(root, year)
            report = annual_audit.status(root)
            _print(args, result, [result["message"], result["note"]] + annual_audit.format_status(report))
            return 0
        if action == "done":
            item = args.item or (positional[0] if positional else "")
            result = annual_audit.done(root, item, note=args.note)
            _print(args, result, [result["message"]] + ["Remaining: " + ", ".join(result["remaining"])] if result["remaining"] else [result["message"]])
            return 0
        if action == "status":
            report = annual_audit.status(root, now=_as_of(args))
            _print(args, report, annual_audit.format_status(report))
            return 0
        if action == "history":
            report = annual_audit.history(root)
            lines = [f"Annual audits: {report['count']}"]
            for row in report["audits"]:
                done = sum(1 for item in row["items"] if item.get("done"))
                lines.append(f"  {row['id']} ({row['year']}): {done}/{len(row['items'])} done" + (" [complete]" if row.get("completed") else " [open]"))
            lines.append(report["note"])
            _print(args, report, lines)
            return 0
    except (Round12Error, ValueError, OSError) as exc:
        return _fail("Annual System Audit", exc, args.json)
    return 2


def cmd_dust_storm(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "configure":
            location = args.location or (positional[0] if positional else "")
            result = dust_storm_guardian.configure(
                root, location, watch_visibility_miles=args.watch_vis, warning_visibility_miles=args.warning_vis,
                danger_visibility_miles=args.danger_vis, wind_warning_mph=args.wind_warning,
                sealed_room_ready=bool(args.sealed_room_ready),
            )
            _print(args, result, [result["message"], result["safety"]["stop_line"]])
            return 0
        if action == "record":
            result = dust_storm_guardian.record(
                root, visibility_miles=args.visibility_mi, wind_mph=args.wind_mph, pm25=args.pm25,
                notes=args.notes, observed_at=args.observed_at or None,
            )
            _print(args, result, dust_storm_guardian.format_report(dict(result["evaluation"], official_warning_note="Local watch only. Not an official dust storm warning.")))
            return 0
        if action == "watch":
            report = dust_storm_guardian.watch(root, now=_as_of(args))
            _print(args, report, dust_storm_guardian.format_report(report))
            return 0
        if action == "status":
            report = dust_storm_guardian.status(root, now=_as_of(args))
            lines = dust_storm_guardian.format_report(report) if report.get("configured") else [report["message"], report["note"], report["safety"]["stop_line"]]
            _print(args, report, lines)
            return 0
        if action == "history":
            rows = dust_storm_guardian.history(root)
            lines = [f"Dust storm readings: {len(rows)}"] + [f"  {row['id']}: visibility {row['visibility_miles']:g} mi at {row['observed_at']}" for row in rows]
            _print(args, {"readings": rows}, lines)
            return 0
    except (Round12Error, ValueError, OSError) as exc:
        return _fail("Dust Storm Guardian", exc, args.json)
    return 2


def cmd_seed_vault(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "add-lot":
            name = args.name or (positional[0] if positional else "")
            crop = args.crop or (positional[1] if len(positional) > 1 else "")
            result = seed_vault.add_lot(
                root, name, crop, quantity=args.quantity, unit=args.unit, owner=args.owner,
                shareable=bool(args.shareable), treated=bool(args.treated), moisture_pct=args.moisture,
                stored_on=args.stored_on or None, location=args.location,
            )
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "test":
            lot = args.lot or (positional[0] if positional else "")
            result = seed_vault.record_test(root, lot, germinated=args.germinated, tested=args.tested, tested_on=args.tested_on or None, note=args.note)
            _print(args, result, [result["message"], result["verdict"], result["note"]])
            return 0
        if action == "withdraw":
            lot = args.lot or (positional[0] if positional else "")
            result = seed_vault.withdraw(
                root, lot, quantity=args.quantity, for_sharing=bool(args.for_sharing),
                rule_check_on=args.rule_checked_on or None, rule_source=args.rule_source, recipient=args.recipient,
            )
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action in ("list", "status"):
            report = seed_vault.status(root, now=_as_of(args))
            _print(args, report, seed_vault.format_status(report))
            return 0
    except (Round12Error, ValueError, OSError) as exc:
        return _fail("Community Seed Vault", exc, args.json)
    return 2


def cmd_rainwater_quality(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        if action == "assess":
            result = rainwater_quality.assess(
                root, roof_material=args.roof, first_flush_diverted=bool(args.first_flush),
                lab_verified=bool(args.lab_verified),
                e_coli_detected=True if args.e_coli_detected else None,
                coliform_detected=True if args.coliform_detected else None,
                turbidity_ntu=args.turbidity, ph=args.ph, lead_ppb=args.lead, nitrate_mg_l=args.nitrate,
                sampled_on=args.sampled_on or None, notes=args.notes,
            )
            _print(args, result, rainwater_quality.format_assessment(result))
            return 0
        if action == "history":
            rows = rainwater_quality.history(root)
            lines = [f"Rainwater assessments: {len(rows)}"] + [f"  {row['id']}: {row['sampled_on']} roof {row['roof_material']} -> {row['verdict']}" for row in rows]
            _print(args, {"assessments": rows}, lines)
            return 0
        if action == "status":
            report = rainwater_quality.status(root)
            _print(args, report, [report["message"], report["note"], report["safety"]["stop_line"]])
            return 0
    except (Round12Error, ValueError, OSError) as exc:
        return _fail("Roof Rainwater Quality Tester", exc, args.json)
    return 2


def cmd_workshop_air(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "assess":
            activity = args.activity or (positional[0] if positional else "")
            result = workshop_air_guard.assess(root, activity, ventilation=args.ventilation, ppe=args.ppe, enclosed=bool(args.enclosed))
            _print(args, result, workshop_air_guard.format_assessment(result))
            return 0
        if action == "history":
            rows = workshop_air_guard.history(root)
            lines = [f"Workshop air screens: {len(rows)}"] + [f"  {row['id']}: {row['activity']} ({row['ventilation']}, {row['ppe']}) -> {row['verdict']}" for row in rows]
            _print(args, {"assessments": rows}, lines)
            return 0
        if action == "status":
            report = workshop_air_guard.status(root)
            _print(args, report, [report["message"], report["note"], report["safety"]["stop_line"]])
            return 0
    except (Round12Error, ValueError, OSError) as exc:
        return _fail("Workshop Dust & Fume Guard", exc, args.json)
    return 2


def cmd_fishing_foraging(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "check-rules":
            location = args.location or (positional[0] if positional else "")
            result = fishing_foraging_log.check_rules(
                root, location, rule_source=args.source_url, checked_on=args.checked_on or None,
                kind=args.kind or "both", notes=args.notes or args.note,
            )
            _print(args, result, [result["message"], result["note"], result["safety"]["stop_line"]])
            return 0
        if action == "log":
            kind = args.kind or (positional[0] if positional else "")
            species = args.species or (positional[1] if len(positional) > 1 else "")
            location = args.location or (positional[2] if len(positional) > 2 else "")
            result = fishing_foraging_log.log_entry(
                root, kind, species, location, count=args.count, kept=not bool(args.release),
                confident_id=bool(args.confident_id), notes=args.notes or args.note,
                harvested_on=args.harvested_on or None,
            )
            _print(args, result, [result["message"]] + result["warnings"] + [result["note"], result["safety"]["stop_line"]])
            return 0
        if action == "list":
            report = fishing_foraging_log.list_entries(root)
            _print(args, report, fishing_foraging_log.format_entries(report))
            return 0
        if action == "status":
            report = fishing_foraging_log.status(root)
            _print(args, report, [report["message"], report["note"], report["safety"]["stop_line"]])
            return 0
    except (Round12Error, ValueError, OSError) as exc:
        return _fail("Fishing & Foraging Log", exc, args.json)
    return 2


def cmd_vehicle_escape(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "plan":
            situation = args.situation or (positional[0] if positional else "")
            result = vehicle_escape_coach.plan(
                root, situation, vehicle=args.vehicle, surface=args.surface,
                alone=bool(args.alone), winch=bool(args.winch), safety_ack=bool(args.safety_ack),
            )
            _print(args, result, vehicle_escape_coach.format_plan(result))
            return 0
        if action == "history":
            rows = vehicle_escape_coach.history(root)
            lines = [f"Recovery plans: {len(rows)}"] + [f"  {row['id']}: {row['situation']} ({row['surface']}) -> {row['verdict']}" for row in rows]
            _print(args, {"plans": rows}, lines)
            return 0
        if action == "status":
            report = vehicle_escape_coach.status(root)
            _print(args, report, [report["message"], report["note"], report["safety"]["stop_line"]])
            return 0
    except (Round12Error, ValueError, OSError) as exc:
        return _fail("Vehicle Escape & Recovery Coach", exc, args.json)
    return 2


def cmd_story_lesson(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "draft":
            title = args.story_title or (positional[0] if positional else "")
            body = args.story_text or (" ".join(positional[1:]) if len(positional) > 1 else "")
            result = story_lesson.draft(root, title, body, told_by=args.told_by, lesson_title=args.lesson_title)
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "revise":
            lesson_id = positional[0] if positional else ""
            body = args.story_text or (" ".join(positional[1:]) if len(positional) > 1 else "")
            result = story_lesson.revise(root, lesson_id, body, story_title=args.story_title, lesson_title=args.lesson_title, told_by=args.told_by or None)
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "review":
            lesson_id = positional[0] if positional else ""
            result = story_lesson.review(
                root, lesson_id, reviewer=args.reviewer, approved=bool(args.approve),
                safety_card_ack=bool(args.safety_card_ack), notes=args.notes,
            )
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "list":
            report = story_lesson.list_lessons(root)
            lines = [f"Lesson drafts: {report['count']}"]
            for row in report["lessons"]:
                lines.append(f"  {row['id']}: {row['lesson_title']} [{row['status']}] hazards: {', '.join(row['hazards']) or 'none'}")
            lines.append(report["note"])
            _print(args, report, lines)
            return 0
        if action == "show":
            lesson_id = positional[0] if positional else ""
            report = story_lesson.show(root, lesson_id)
            _print(args, report, story_lesson.format_lesson(report))
            return 0
        if action == "export":
            lesson_id = positional[0] if positional else ""
            output = args.output or (positional[1] if len(positional) > 1 else "")
            result = story_lesson.export_lesson(root, lesson_id, output)
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "status":
            report = story_lesson.status(root)
            lines = [f"Story lessons: {report['count']} (approved {report['approved']}, needs review {report['needs_review']}, changes requested {report['changes_requested']})", report["note"], report["safety"]["stop_line"]]
            _print(args, report, lines)
            return 0
    except (Round12Error, ValueError, OSError) as exc:
        return _fail("Story-to-Lesson Converter", exc, args.json)
    return 2


HANDLERS = {
    "elder-fall-watch": cmd_elder_fall_watch,
    "microgrid-fairness": cmd_microgrid_fairness,
    "annual-audit": cmd_annual_audit,
    "dust-storm": cmd_dust_storm,
    "seed-vault": cmd_seed_vault,
    "rainwater-quality": cmd_rainwater_quality,
    "workshop-air": cmd_workshop_air,
    "fishing-foraging": cmd_fishing_foraging,
    "vehicle-escape": cmd_vehicle_escape,
    "story-lesson": cmd_story_lesson,
}
