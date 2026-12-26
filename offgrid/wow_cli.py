"""CLI parsers and handlers for the Wow Tier 2 part 1 tools."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional

from . import (
    breakdown_predictor,
    camp_pack,
    drone_delivery,
    rig_spotter,
    safety_cards,
    user_clone,
    wow_common,
)
from .wow_common import WowError


def _workspace(args: Any) -> Path:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser().resolve()
    if not root.is_dir():
        raise WowError(f"workspace does not exist: {root}")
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
    return wow_common.parse_datetime(value, "as of")


def add_parsers(subparsers: Any, add_common: Any) -> None:
    clone = subparsers.add_parser(
        "user-clone", help="Clone of the User: answers only from one person's recordings, with citations, labeled AI, consent and revoke"
    )
    clone.add_argument("action", choices=["configure", "add-recording", "ask", "revoke", "recordings", "status"], nargs="?", default="status")
    clone.add_argument("args", nargs="*", help="configure/revoke/recordings: PERSON; add-recording: PERSON TITLE [TEXT]; ask: PERSON QUESTION")
    clone.add_argument("--person", default="", help="person name for the clone")
    clone.add_argument("--owner", default="", help="who keeps this local clone setup")
    clone.add_argument("--consent", action="store_true", help="confirm the person gave explicit consent for this local clone")
    clone.add_argument("--title", default="", help="add-recording: recording title")
    clone.add_argument("--text", default="", help="add-recording: recording text or transcript")
    clone.add_argument("--recorded-on", default="", help="add-recording: date YYYY-MM-DD (default today)")
    clone.add_argument("--question", default="", help="ask: question for the clone")
    clone.add_argument("--limit", default=3, help="ask: maximum citations, 1 to 5")
    clone.add_argument("--json", action="store_true")
    add_common(clone, include_verify=False)

    breakdown = subparsers.add_parser(
        "predict-breakdown", help="Predict the Breakdown: rule-based equipment risk from your local service, repair, symptom, and runtime records"
    )
    breakdown.add_argument("action", choices=["add-equipment", "record", "predict", "status"], nargs="?", default="status")
    breakdown.add_argument("args", nargs="*", help="add-equipment/predict: NAME; record: NAME KIND")
    breakdown.add_argument("--name", default="", help="equipment name")
    breakdown.add_argument("--kind", default="", help="equipment kind (generator, battery, pump, vehicle, appliance, other) or event kind (service, repair, symptom, runtime)")
    breakdown.add_argument("--installed-on", default="", help="add-equipment: install date YYYY-MM-DD (default today)")
    breakdown.add_argument("--expected-life-years", default=10, help="add-equipment: expected life in years, 1 to 50")
    breakdown.add_argument("--service-interval-days", default=180, help="add-equipment: service interval in days, 7 to 730")
    breakdown.add_argument("--event-kind", default="", help="record: service, repair, symptom, or runtime")
    breakdown.add_argument("--at", default="", help="record: event date YYYY-MM-DD (default today)")
    breakdown.add_argument("--runtime-hours", default=None, help="record runtime: hours added since the last record")
    breakdown.add_argument("--severity", default="", help="record symptom: low, medium, or high")
    breakdown.add_argument("--note", default="", help="short note")
    breakdown.add_argument("--json", action="store_true")
    add_common(breakdown, include_verify=False)

    drone = subparsers.add_parser(
        "drone-delivery", help="Drone Delivery: pad-to-pad first, staged, with a legal check gate; planning only, no flight control"
    )
    drone.add_argument("action", choices=["configure", "law-check", "plan", "record-flight", "status"], nargs="?", default="status")
    drone.add_argument("args", nargs="*", help="law-check: optional URL; record-flight: STAGE")
    drone.add_argument("--home-pad", default="", help="configure: home pad name")
    drone.add_argument("--dest-pad", default="", help="configure: destination pad name")
    drone.add_argument("--distance-m", default=None, help="configure: pad-to-pad distance in metres, 10 to 5000")
    drone.add_argument("--aircraft", default="", help="configure: aircraft model or label")
    drone.add_argument("--max-payload-kg", default=2.0, help="configure: maximum payload in kg, 0.1 to 5")
    drone.add_argument("--max-wind-mph", default=20.0, help="configure: maximum wind in mph")
    drone.add_argument("--beyond-visual-line-of-sight", action="store_true", help="configure: route is beyond visual line of sight (refused in this build)")
    drone.add_argument("--over-people", action="store_true", help="configure: route flies over people (refused in this build)")
    drone.add_argument("--controlled-airspace", action="store_true", help="configure: route is in controlled airspace")
    drone.add_argument("--airspace-authorized", action="store_true", help="configure: you already hold current FAA airspace authorization")
    drone.add_argument("--night", action="store_true", help="configure: night flight planned")
    drone.add_argument("--anti-collision-lights", action="store_true", help="configure: aircraft has anti-collision lights")
    drone.add_argument("--source-url", default="", help="law-check: https link to current FAA or local drone rules")
    drone.add_argument("--checked-on", default="", help="law-check: date YYYY-MM-DD you checked the rules")
    drone.add_argument("--confirmed", action="store_true", help="law-check: confirm you checked current rules")
    drone.add_argument("--payload-kg", default=0.0, help="plan: package weight in kg (0 plans stage one only)")
    drone.add_argument("--wind-mph", default=0.0, help="plan: expected wind in mph")
    drone.add_argument("--stage", default="", help="record-flight: 1 or 2")
    drone.add_argument("--passed", action="store_true", help="record-flight: the real flight passed")
    drone.add_argument("--failed", action="store_true", help="record-flight: the real flight failed")
    drone.add_argument("--note", default="", help="record-flight note")
    drone.add_argument("--at", default="", help="record-flight: flight date YYYY-MM-DD (default today)")
    drone.add_argument("--as-of", default="", help="optional date or ISO time for status or law age")
    drone.add_argument("--json", action="store_true")
    add_common(drone, include_verify=False)

    camp = subparsers.add_parser(
        "camp-pack", help="Camp Packs Itself: local packing sequencer, verification, and interlocks; does not pack items or control hardware"
    )
    camp.add_argument("action", choices=["plan", "next", "pack", "verify", "status"], nargs="?", default="status")
    camp.add_argument("args", nargs="*", help="plan: NAME; pack: ITEM_ID")
    camp.add_argument("--name", default="", help="plan: camp pack name")
    camp.add_argument("--people", default=1, help="plan: number of people, 1 to 20")
    camp.add_argument("--days", default=1, help="plan: number of days, 1 to 30")
    camp.add_argument("--mode", default="tent", help="plan: tent, rv, or cabin")
    camp.add_argument("--item", default="", help="pack: item id such as water or stove")
    camp.add_argument("--json", action="store_true")
    add_common(camp, include_verify=False)

    spotter = subparsers.add_parser(
        "rig-spotter", help="Rig Spotter: guidance-first spotting steps and clearance check; no autonomous driving claims"
    )
    spotter.add_argument("action", choices=["configure", "plan", "clearance", "status", "history"], nargs="?", default="status")
    spotter.add_argument("args", nargs="*", help="plan: MANEUVER; clearance: OVERHEAD_FT")
    spotter.add_argument("--vehicle", default="rv", help="configure: rv, van, truck, car, or trailer")
    spotter.add_argument("--height-ft", default=11.0, help="configure: rig height in feet, 3 to 15")
    spotter.add_argument("--width-ft", default=8.5, help="configure: rig width in feet, 4 to 10")
    spotter.add_argument("--length-ft", default=30.0, help="configure: rig length in feet, 8 to 70")
    spotter.add_argument("--trailer-ft", default=0.0, help="configure: trailer length in feet, 0 to 40")
    spotter.add_argument("--maneuver", default="", help="plan: straight_back, left_turn, right_turn, parking, or departure")
    spotter.add_argument("--no-spotter", action="store_true", help="plan: no spotter is available; gives get-out-and-look steps only")
    spotter.add_argument("--overhead-ft", default=None, help="clearance: measured overhead clearance in feet")
    spotter.add_argument("--json", action="store_true")
    add_common(spotter, include_verify=False)


def cmd_user_clone(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        person = args.person or (positional[0] if positional else "")
        if action == "configure":
            result = user_clone.configure(root, person, consent=bool(args.consent), owner=args.owner, now=_as_of(args))
            lines = [result["message"], result["profile"]["label"]] + ["  - " + note for note in result["notes"]]
            for card in result.get("safety") or []:
                lines.extend(safety_cards.format_card(card))
            _print(args, result, lines)
            return 0
        if action == "add-recording":
            title = args.title or (positional[1] if len(positional) > 1 else "")
            text = args.text or (" ".join(positional[2:]) if len(positional) > 2 else "")
            result = user_clone.add_recording(root, person, title, text, recorded_on=args.recorded_on or None, now=_as_of(args))
            _print(args, result, [result["message"], result["label"], result["note"]])
            return 0
        if action == "ask":
            question = args.question or (" ".join(positional[1:]) if len(positional) > 1 else "")
            result = user_clone.ask(root, person, question, limit=args.limit, now=_as_of(args))
            _print(args, result, user_clone.format_ask(result))
            return 0
        if action == "revoke":
            result = user_clone.revoke(root, person, now=_as_of(args))
            lines = [result["message"]]
            for card in result.get("safety") or []:
                lines.extend(safety_cards.format_card(card))
            _print(args, result, lines)
            return 0
        if action == "recordings":
            report = user_clone.recordings(root, person)
            lines = [f"Recordings for {report['person']}: {report['count']} ({report['label']})"]
            for row in report["recordings"]:
                lines.append(f"  [{row['id']}] {row['title']} ({row['recorded_on']}), {row['characters']} characters")
            if not report["recordings"]:
                lines.append("  None yet. Run: offgrid user-clone add-recording \\\"NAME\\\" \\\"Title\\\" --text \\\"...\\\"")
            lines.append(report["note"])
            _print(args, report, lines)
            return 0
        if action == "status":
            report = user_clone.status(root)
            lines = [report["message"]]
            for row in report["people"]:
                lines.append(
                    f"  {row['person']}: consent {'yes' if row['consent'] else 'NO'}, recordings {row['recording_count']}, questions {row['query_count']}; label: {row['label']}"
                )
            lines.append(report["note"])
            for card in report.get("safety") or []:
                lines.extend(safety_cards.format_card(card))
            _print(args, report, lines)
            return 0
    except (WowError, ValueError, OSError) as exc:
        return _fail("Clone of the User", exc, args.json)
    return 2


def cmd_predict_breakdown(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        name = args.name or (positional[0] if positional else "")
        if action == "add-equipment":
            result = breakdown_predictor.add_equipment(
                root,
                name,
                kind=args.kind or "other",
                installed_on=args.installed_on or None,
                expected_life_years=args.expected_life_years,
                service_interval_days=args.service_interval_days,
                now=_as_of(args),
            )
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "record":
            kind = args.event_kind or (positional[1] if len(positional) > 1 else "") or args.kind
            result = breakdown_predictor.record_event(
                root,
                name,
                kind,
                at=args.at or None,
                runtime_hours=args.runtime_hours,
                severity=args.severity,
                note=args.note,
                now=_as_of(args),
            )
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "predict":
            result = breakdown_predictor.predict(root, name, now=_as_of(args))
            _print(args, result, breakdown_predictor.format_prediction(result))
            return 0
        if action == "status":
            report = breakdown_predictor.status(root)
            lines = [report["message"]]
            for row in report["equipment"]:
                lines.append(
                    f"  {row['name']} ({row['kind']}, installed {row['installed_on']}): {row['events']} record(s), last risk {row['last_level'] or 'not predicted'}"
                )
            lines.append(report["note"])
            _print(args, report, lines)
            return 0
    except (WowError, ValueError, OSError) as exc:
        return _fail("Predict the Breakdown", exc, args.json)
    return 2


def cmd_drone_delivery(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "configure":
            result = drone_delivery.configure(
                root,
                args.home_pad,
                args.dest_pad,
                distance_m=args.distance_m,
                aircraft=args.aircraft,
                max_payload_kg=args.max_payload_kg,
                max_wind_mph=args.max_wind_mph,
                vlos=not bool(args.beyond_visual_line_of_sight),
                over_people=bool(args.over_people),
                controlled_airspace=bool(args.controlled_airspace),
                airspace_authorized=bool(args.airspace_authorized),
                night=bool(args.night),
                anti_collision_lights=bool(args.anti_collision_lights),
            )
            lines = [result["message"]] + ["  - " + note for note in result["notes"]]
            for card in result.get("safety") or []:
                lines.extend(safety_cards.format_card(card))
            _print(args, result, lines)
            return 0
        if action == "law-check":
            url = args.source_url or (positional[0] if positional else "")
            result = drone_delivery.law_check(root, url, args.checked_on, confirmed=bool(args.confirmed), now=_as_of(args))
            _print(args, result, [result["message"], result["reason"], result["note"]])
            return 0
        if action == "plan":
            result = drone_delivery.plan(root, payload_kg=args.payload_kg, wind_mph=args.wind_mph, now=_as_of(args))
            _print(args, result, drone_delivery.format_plan(result))
            return 0
        if action == "record-flight":
            stage = args.stage or (positional[0] if positional else "")
            if args.passed and args.failed:
                raise WowError("choose either --passed or --failed, not both")
            if not args.passed and not args.failed:
                raise WowError("choose --passed or --failed so the real flight result is clear")
            result = drone_delivery.record_flight(
                root, stage, passed=bool(args.passed), note=args.note, at=args.at or None, now=_as_of(args)
            )
            lines = [result["message"], result["note"]]
            for card in result.get("safety") or []:
                lines.extend(safety_cards.format_card(card))
            _print(args, result, lines)
            return 0
        if action == "status":
            report = drone_delivery.status(root, now=_as_of(args))
            site = report.get("site")
            lines = [report["message"]]
            if site:
                lines.append(
                    f"Route: {site['home_pad']} -> {site['dest_pad']}, {site['distance_m']} m, aircraft {site['aircraft']}; VLOS: {'yes' if site['vlos'] else 'no'}; over people: {'yes' if site['over_people'] else 'no'}"
                )
            lines.append(f"Rules check: {'current' if report['law']['current'] else 'NOT current'} - {report['law']['reason']}")
            lines.append(f"Stage one passed: {'yes' if report['stage_one_passed'] else 'no'}; flights recorded: {report['flight_count']}; plans: {report['plan_count']}")
            lines.append(report["note"])
            for card in report.get("safety") or []:
                lines.extend(safety_cards.format_card(card))
            _print(args, report, lines)
            return 0
    except (WowError, ValueError, OSError) as exc:
        return _fail("Drone Delivery", exc, args.json)
    return 2


def cmd_camp_pack(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "plan":
            name = args.name or (" ".join(positional).strip() if positional else "")
            result = camp_pack.plan(root, name, people=args.people, days=args.days, mode=args.mode)
            lines = [result["message"]]
            for row in result["items"]:
                lines.append(f"  {row['sequence']}. {row['id']}: {row['title']} ({row['qty']} {row['unit']})")
            lines.append(result["note"])
            for card in result.get("safety") or []:
                lines.extend(safety_cards.format_card(card))
            _print(args, result, lines)
            return 0
        if action == "next":
            result = camp_pack.next_item(root)
            lines = [result["message"]]
            if result.get("blocked_by"):
                lines.append("Blocked by: " + ", ".join(result["blocked_by"]))
            lines.append(result["note"])
            _print(args, result, lines)
            return 0
        if action == "pack":
            item_id = args.item or (positional[0] if positional else "")
            result = camp_pack.pack_item(root, item_id)
            _print(args, result, [result["message"]])
            return 0
        if action == "verify":
            result = camp_pack.verify(root)
            _print(args, result, result["lines"])
            return 0
        if action == "status":
            report = camp_pack.status(root)
            lines = [report["message"]]
            for row in report["packs"]:
                lines.append(
                    f"  {row['id']}: {row['name']} ({row['mode']}, {row['people']} people, {row['days']} days) - {row['packed_count']}/{row['item_count']} packed, status {row['status']}"
                )
            lines.append(report["note"])
            for card in report.get("safety") or []:
                lines.extend(safety_cards.format_card(card))
            _print(args, report, lines)
            return 0
    except (WowError, ValueError, OSError) as exc:
        return _fail("Camp Packs Itself", exc, args.json)
    return 2


def cmd_rig_spotter(args: Any) -> int:
    try:
        root = _workspace(args)
        action = args.action
        positional = _positional(args)
        if action == "configure":
            result = rig_spotter.configure(
                root,
                vehicle=args.vehicle,
                height_ft=args.height_ft,
                width_ft=args.width_ft,
                length_ft=args.length_ft,
                trailer_ft=args.trailer_ft,
            )
            lines = [result["message"], result["note"]]
            for card in result.get("safety") or []:
                lines.extend(safety_cards.format_card(card))
            _print(args, result, lines)
            return 0
        if action == "plan":
            maneuver = args.maneuver or (positional[0] if positional else "")
            result = rig_spotter.plan(root, maneuver, spotter=not bool(args.no_spotter))
            _print(args, result, rig_spotter.format_plan(result))
            return 0
        if action == "clearance":
            overhead = args.overhead_ft if args.overhead_ft is not None else (positional[0] if positional else None)
            if overhead in (None, ""):
                raise WowError("give the overhead clearance in feet: offgrid rig-spotter clearance 12")
            result = rig_spotter.clearance(root, overhead)
            lines = [result["message"], result["note"]]
            for card in result.get("safety") or []:
                lines.extend(safety_cards.format_card(card))
            _print(args, result, lines)
            return 0
        if action == "history":
            report = rig_spotter.history(root)
            lines = [f"Spotter plans: {report['count']}"]
            for row in report["plans"]:
                lines.append(f"  {row['id']}: {row['maneuver']} -> {row['verdict']} at {row['at']}")
            lines.append(report["note"])
            _print(args, report, lines)
            return 0
        if action == "status":
            report = rig_spotter.status(root)
            lines = [report["message"]]
            for card in report.get("safety") or []:
                lines.extend(safety_cards.format_card(card))
            _print(args, report, lines)
            return 0
    except (WowError, ValueError, OSError) as exc:
        return _fail("Rig Spotter", exc, args.json)
    return 2


HANDLERS = {
    "user-clone": cmd_user_clone,
    "predict-breakdown": cmd_predict_breakdown,
    "drone-delivery": cmd_drone_delivery,
    "camp-pack": cmd_camp_pack,
    "rig-spotter": cmd_rig_spotter,
}
