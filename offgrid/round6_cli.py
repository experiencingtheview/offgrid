"""CLI parsers and handlers for the round six product follow-ups."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import (
    apprentice_exchange,
    blackout_radio,
    doctor_bag,
    fuel_prophet,
    kit_graduation,
    legacy_mode,
    neighborhood_watch,
    rig_twin,
    round6_common,
    safety_cards,
    scavenger_route,
    water_harvest,
)
from .round6_common import Round6Error


def _workspace(args: Any) -> Path:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser().resolve()
    if not root.is_dir():
        raise Round6Error(f"workspace does not exist: {root}")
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


def _passphrase(args: Any) -> str:
    file_arg = str(getattr(args, "passphrase_file", "") or "").strip()
    env_name = str(getattr(args, "passphrase_env", "") or "").strip()
    if file_arg:
        path = Path(file_arg).expanduser()
        if path.is_symlink() or not path.is_file():
            raise Round6Error("passphrase file must be a regular file")
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) != 1 or not lines[0]:
            raise Round6Error("passphrase file must contain exactly one non-empty line")
        return lines[0]
    if env_name:
        value = os.environ.get(env_name, "")
        if not value:
            raise Round6Error(f"environment variable {env_name} is empty or not set")
        return value
    raise Round6Error("use --passphrase-file PATH or --passphrase-env NAME; the passphrase is never stored")


def _comma(value: Any) -> List[str]:
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def add_parsers(subparsers: Any, add_common: Any) -> None:
    kit = subparsers.add_parser(
        "kit-graduation", help="Kit Graduation Day: first-week security check, salvage passport, and backup drill"
    )
    kit.add_argument("action", choices=["start", "status", "complete", "graduate"])
    kit.add_argument("args", nargs="*", help="complete: DAY (security-check, salvage-passport, backup-drill)")
    kit.add_argument("--owner", default="", help="name for the certificate record")
    kit.add_argument("--backup", default="", help="backup file for the backup drill")
    kit.add_argument("--note", default="", help="short completion note")
    pass_group = kit.add_mutually_exclusive_group()
    pass_group.add_argument("--passphrase-file", default="", metavar="PATH", help="private one-line passphrase file")
    pass_group.add_argument("--passphrase-env", default="", metavar="NAME", help="environment variable with the passphrase")
    kit.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(kit, include_verify=False)

    route = subparsers.add_parser(
        "scavenger-route", help="legal salvage sources, seasonal finds, fuel-efficient route plan, and offline map sketch"
    )
    route.add_argument(
        "action",
        choices=["templates", "sources", "add", "plan", "map", "passport", "passport-add"],
    )
    route.add_argument("args", nargs="*", help="add: NAME; plan: optional start; map: OUTPUT")
    route.add_argument("--kind", default="", help="source kind (see templates)")
    route.add_argument("--town", default="")
    route.add_argument("--legal-basis", default="", help="public_reuse_area, store_resale, owner_permission, or event_permission")
    route.add_argument("--rules", default="", help="site rules you checked")
    route.add_argument("--rules-checked", action="store_true", help="confirm you read and checked the site rules")
    route.add_argument("--finds", default="", help="comma list of typical finds")
    route.add_argument("--season-months", default="", help="comma list of months 1-12")
    route.add_argument("--season-note", default="")
    route.add_argument("--lat", default=None)
    route.add_argument("--lon", default=None)
    route.add_argument("--contact", default="")
    route.add_argument("--start", default="", help="start point as latitude,longitude")
    route.add_argument("--month", type=int, default=None)
    route.add_argument("--round-trip", action="store_true")
    route.add_argument("--mpg", default=None, help="vehicle fuel efficiency in miles per gallon")
    route.add_argument("--l-per-100km", default=None, help="vehicle fuel efficiency in liters per 100 km")
    route.add_argument("--output", default="", help="map HTML file (new file only)")
    route.add_argument("--source", default="", help="passport-add: where the item came from")
    route.add_argument("--item", default="", help="passport-add: what you found")
    route.add_argument("--condition", default="")
    route.add_argument("--safety-note", default="")
    route.add_argument("--found-on", default="")
    route.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(route, include_verify=False)

    twin = subparsers.add_parser(
        "rig-twin", help="Rig Health Twin: parts, age, service history, scavenged vs new, predicted wear"
    )
    twin.add_argument("action", choices=["status", "add", "service", "name"])
    twin.add_argument("args", nargs="*", help="add: SYSTEM PART; service: PART_ID; name: NEW_NAME")
    twin.add_argument("--source", default="new", help="new, refurbished, scavenged, or unknown")
    twin.add_argument("--installed", default="", help="installed date YYYY-MM-DD")
    twin.add_argument("--life-months", default="", help="expected life in months")
    twin.add_argument("--service-months", default=12, help="service interval in months")
    twin.add_argument("--note", default="")
    twin.add_argument("--date", default="", help="service date YYYY-MM-DD")
    twin.add_argument("--kind", default="service", help="service kind")
    twin.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(twin, include_verify=False)

    bag = subparsers.add_parser(
        "doctor-bag", help="Doctor's Bag: read-only diagnostic folder for a USB stick"
    )
    bag.add_argument("action", choices=["build", "verify", "run"])
    bag.add_argument("args", nargs="*", help="build: NEW_FOLDER; verify: BAG; run: BAG")
    bag.add_argument("--label", default="", help="optional owner or kit label")
    bag.add_argument("--check-dir", default="", help="OffGrid folder to inspect (read-only)")
    bag.add_argument("--output", default="", help="save the plain report to a new file")
    bag.add_argument("--json", action="store_true", help="machine-readable output")
    add_common(bag, include_verify=False)

    watch = subparsers.add_parser(
        "neighborhood-watch", help="opt-in alert pattern sharing over mesh; never camera feeds"
    )
    watch.add_argument("action", choices=["status", "enable", "disable", "record", "bulletin", "receive", "summary"])
    watch.add_argument("args", nargs="*", help="enable: AREA; receive: optional bulletin file")
    watch.add_argument("--consent", action="store_true", help="explicit consent to opt in")
    watch.add_argument("--alerts-file", default="", help="JSON list of alerts (key, severity, optional at)")
    watch.add_argument("--hub-url", default="", help="local RV Hub URL to read alerts from")
    watch.add_argument("--hub-token-env", default="", metavar="NAME")
    watch.add_argument("--bulletin-file", default="", help="neighbor bulletin JSON file to receive")
    watch.add_argument("--hours", type=int, default=24, help="pattern window in hours (6 to 168)")
    watch.add_argument("--json", action="store_true")
    add_common(watch, include_verify=False)

    fuel = subparsers.add_parser(
        "fuel-prophet", help="Fuel & Propane Prophet: learn burn rate and forecast run-out and town-run timing"
    )
    fuel.add_argument("action", choices=["list", "add-tank", "reading", "estimate"])
    fuel.add_argument("args", nargs="*", help="add-tank: NAME; reading: TANK_ID LEVEL; estimate: optional TANK_ID")
    fuel.add_argument("--fuel", default="propane", help="propane, gasoline, diesel, or kerosene")
    fuel.add_argument("--capacity", default="", help="tank capacity")
    fuel.add_argument("--unit", default="gal", help="gal, L, lb, or kg")
    fuel.add_argument("--reserve", default=0, help="reserve level in the same unit")
    fuel.add_argument("--plan-ahead", default=5, help="days you want before a town run")
    fuel.add_argument("--refill-lead", default=3, help="days a refill takes")
    fuel.add_argument("--level", default=None, help="level reading")
    fuel.add_argument("--at", default="", help="reading time (YYYY-MM-DD or ISO date and time)")
    fuel.add_argument("--note", default="")
    fuel.add_argument("--json", action="store_true")
    add_common(fuel, include_verify=False)

    apprentice = subparsers.add_parser(
        "apprentice-exchange", help="learner-mentor pairing over mesh, lesson plan references, sign-offs, swap credit"
    )
    apprentice.add_argument(
        "action",
        choices=["status", "add-member", "offer", "accept", "revoke", "plan", "sign-off", "swap", "credits"],
    )
    apprentice.add_argument("args", nargs="*", help="add-member: NAME; offer: LEARNER MENTOR [SKILLS]; accept/plan/sign-off/swap: PAIRING_ID")
    apprentice.add_argument("--role", default="both", help="learner, mentor, or both")
    apprentice.add_argument("--skills", default="", help="comma list of skills")
    apprentice.add_argument("--mesh-id", default="", help="optional public mesh alias")
    apprentice.add_argument("--mentor", default="", help="mentor member id")
    apprentice.add_argument("--learner", default="", help="learner member id")
    apprentice.add_argument("--actor", default="", help="member id revoking a pairing")
    apprentice.add_argument("--topics", default="", help="comma list of Learning Center topic ids")
    apprentice.add_argument("--goals", default="")
    apprentice.add_argument("--skill", default="")
    apprentice.add_argument("--safety-card", default="", help="safety card id for the sign-off")
    apprentice.add_argument("--mentor-confirmed", action="store_true")
    apprentice.add_argument("--learner-confirmed", action="store_true")
    apprentice.add_argument("--teacher", default="", help="member id teaching a swap")
    apprentice.add_argument("--hours", default="", help="swap hours")
    apprentice.add_argument("--on", default="", help="date YYYY-MM-DD for sign-off or swap")
    apprentice.add_argument("--note", default="", help="sign-off note")
    apprentice.add_argument("--json", action="store_true")
    add_common(apprentice, include_verify=False)

    radio = subparsers.add_parser(
        "blackout-radio", help="Blackout Radio Hour: scheduled mesh bulletin with roads, water, help needed, and morale"
    )
    radio.add_argument("action", choices=["status", "enable", "disable", "outage", "add-item", "bulletin"])
    radio.add_argument("args", nargs="*", help="outage: on|off; add-item: SECTION TEXT")
    radio.add_argument("--station", default="OffGrid Radio")
    radio.add_argument("--consent", action="store_true", help="explicit consent to enable")
    radio.add_argument("--schedule", default="", help="comma list of HH:MM times (default 08:00,18:00)")
    radio.add_argument("--max-chars", type=int, default=240)
    radio.add_argument("--expires", default="", help="expiry date/time for an item (default 24 hours)")
    radio.add_argument("--source", default="", help="who or what the item came from")
    radio.add_argument("--force", action="store_true", help="build a drill bulletin while outage mode is off")
    radio.add_argument("--json", action="store_true")
    add_common(radio, include_verify=False)

    water = subparsers.add_parser(
        "water-harvest", help="Water Harvesting Optimizer: roof, rainfall, first-flush, filter, tank, and barrel math"
    )
    water.add_argument("--roof-length", required=True, help="roof footprint length")
    water.add_argument("--roof-width", required=True, help="roof footprint width")
    water.add_argument("--roof-unit", default="ft", help="ft or m")
    water.add_argument("--rainfall", required=True, help="12 monthly rainfall values, or one value for every month")
    water.add_argument("--rainfall-unit", default="in", help="in or mm")
    water.add_argument("--events", default="8", help="12 monthly rain event counts, or one count for every month")
    water.add_argument("--runoff", default=0.85, help="runoff coefficient 0.1 to 1.0 (assumption)")
    water.add_argument("--filter-eff", default=0.90, help="filter efficiency 0.1 to 1.0 (assumption)")
    water.add_argument("--first-flush", default=2.0, help="first flush depth in mm per rain event")
    water.add_argument("--daily-use", required=True, help="daily water use in the chosen volume unit")
    water.add_argument("--volume-unit", default="gal", help="gal or L")
    water.add_argument("--tank-size", default=None, help="existing or planned tank size in the chosen unit")
    water.add_argument("--barrel-size", default=None, help="barrel size in the chosen unit")
    water.add_argument("--storage-days", default=14, help="days of storage to plan for")
    water.add_argument("--json", action="store_true")
    add_common(water, include_verify=False)

    legacy = subparsers.add_parser(
        "legacy", help="Legacy Mode: owner-configured incapacity, data inheritance, system transfer, and stories"
    )
    legacy.add_argument(
        "action",
        choices=["status", "configure", "activate", "revoke", "add-story", "add-transfer", "show", "export"],
    )
    legacy.add_argument("args", nargs="*", help="export: NEW_FOLDER")
    legacy.add_argument("--i-am-the-owner", action="store_true", help="explicit owner confirmation")
    legacy.add_argument("--for-trusted-person", action="store_true", help="view or export as a trusted person while active")
    legacy.add_argument("--owner-name", default="")
    legacy.add_argument("--trusted-contact", dest="helper_contact", default="")
    legacy.add_argument("--incapacity-notes", default="")
    legacy.add_argument("--data-recipient", default="")
    legacy.add_argument("--backup-location", default="")
    legacy.add_argument("--passphrase-location", dest="phrase_location", default="")
    legacy.add_argument("--include", default="", help="comma list: notes, progress, settings_non_secret, stories")
    legacy.add_argument("--transfer-notes", default="")
    legacy.add_argument("--title", default="")
    legacy.add_argument("--body", default="")
    legacy.add_argument("--told-on", default="")
    legacy.add_argument("--system", default="")
    legacy.add_argument("--handover-to", default="")
    legacy.add_argument("--note", default="")
    legacy.add_argument("--json", action="store_true")
    add_common(legacy, include_verify=False)

    card = subparsers.add_parser("safety-card", help="hazard explanations with why, signs, safe steps, stop line, and sources")
    card.add_argument("action", choices=["list", "show"])
    card.add_argument("card_id", nargs="?", default="")
    card.add_argument("--json", action="store_true")
    add_common(card, include_verify=False)


def cmd_kit_graduation(args: Any) -> int:
    root = _workspace(args)
    try:
        if args.action == "start":
            report = kit_graduation.start(root, owner=args.owner)
            _print(args, report, kit_graduation.format_status(report))
            return 0
        if args.action == "status":
            report = kit_graduation.status(root)
            _print(args, report, kit_graduation.format_status(report))
            return 0
        if args.action == "graduate":
            result = kit_graduation.graduate(root)
            _print(args, result, [result["message"], "  Certificate: " + result["certificate"]["title"] + " (" + result["certificate"]["fingerprint"] + ")"])
            return 0
        if args.action == "complete":
            day = args.args[0] if args.args else ""
            passphrase = _passphrase(args) if day == "backup-drill" else ""
            result = kit_graduation.complete(root, day, backup=args.backup, passphrase=passphrase, note=args.note)
            _print(args, result, [result["message"], kit_graduation.format_status(result["status"])[0], "  Next step: " + result["status"]["next_step"]])
            return 0
    except (kit_graduation.GraduationError, Round6Error, ValueError) as exc:
        return _fail("Kit Graduation Day", exc, args.json)
    return 2


def cmd_scavenger_route(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        if action == "templates":
            data = scavenger_route.templates()
            lines = ["Legal salvage source kinds:"]
            for item in data:
                lines.append(f"  {item['kind']}: {item['label']} - finds: {', '.join(item['typical_finds'])}. Season: {item['season_note']}")
            _print(args, data, lines)
            return 0
        if action == "sources":
            rows = scavenger_route.list_sources(root)
            lines = [f"Saved legal salvage sources: {len(rows)}"]
            for row in rows:
                lines.append(f"  {row['id']}: {row['name']} ({row['kind_label']}) in {row['town'] or 'town not set'}; rules: {row['rules']}")
                if row.get("lat") is not None:
                    lines.append(f"     Coordinates: {row['lat']}, {row['lon']}; seasons: {row['season_months'] or 'all year'}")
            if not rows:
                lines.append("  None yet. Add a source only after you check its rules: offgrid scavenger-route add NAME --kind ... --legal-basis ... --rules '...' --rules-checked")
            _print(args, rows, lines)
            return 0
        if action == "add":
            if not args.args:
                raise Round6Error("give the source name: offgrid scavenger-route add NAME ...")
            source = scavenger_route.add_source(
                root,
                args.args[0],
                kind=args.kind,
                town=args.town,
                legal_basis=args.legal_basis,
                rules=args.rules,
                rules_checked=bool(args.rules_checked),
                finds=_comma(args.finds),
                season_months=_comma(args.season_months),
                season_note=args.season_note,
                lat=args.lat,
                lon=args.lon,
                contact=args.contact,
            )
            _print(args, source, [f"Saved legal salvage source {source['id']}: {source['name']} ({source['kind_label']}).", f"  Rules checked on {source['rules_checked_on']}: {source['rules']}", "  Next: offgrid scavenger-route plan --month N"])
            return 0
        if action == "plan":
            start = (args.args[0] if args.args else args.start) or ""
            if args.mpg not in (None, ""):
                efficiency, unit = args.mpg, "mpg"
            elif args.l_per_100km not in (None, ""):
                efficiency, unit = args.l_per_100km, "l_per_100km"
            else:
                efficiency, unit = None, "mpg"
            plan = scavenger_route.plan_route(
                root, start=start, month=args.month, round_trip=bool(args.round_trip), fuel_efficiency=efficiency, efficiency_unit=unit
            )
            _print(args, plan, scavenger_route.format_route(plan))
            return 0
        if action == "map":
            output = args.output or (args.args[0] if args.args else "")
            if not output:
                raise Round6Error("give a new HTML output file: offgrid scavenger-route map ~/Desktop/route.html")
            plan = scavenger_route.plan_route(root, start=args.start, month=args.month)
            result = scavenger_route.export_route_map(root, plan, output)
            _print(args, result, [f"Offline route map written: {result['map_file']}", f"  {result['note']}"])
            return 0
        if action == "passport":
            rows = scavenger_route.passport(root)
            _print(args, rows, scavenger_route.format_passport(rows))
            return 0
        if action == "passport-add":
            entry = scavenger_route.add_passport_entry(
                root,
                source=args.source,
                item=args.item,
                condition=args.condition,
                safety_note=args.safety_note,
                found_on=args.found_on or None,
            )
            _print(args, entry, [f"Passport entry saved: {entry['id']} - {entry['item']} from {entry['source']} on {entry['found_on']}"])
            return 0
    except (Round6Error, ValueError) as exc:
        return _fail("Scavenger route", exc, args.json)
    return 2


def cmd_rig_twin(args: Any) -> int:
    root = _workspace(args)
    try:
        if args.action == "status":
            report = rig_twin.status(root)
            _print(args, report, rig_twin.format_status(report))
            return 0
        if args.action == "name":
            if not args.args:
                raise Round6Error("give the rig name: offgrid rig-twin name \"My RV\"")
            result = rig_twin.set_rig_name(root, args.args[0])
            _print(args, result, [f"Rig name saved: {result['rig_name']}"])
            return 0
        if args.action == "add":
            if len(args.args) < 2:
                raise Round6Error("give SYSTEM and PART: offgrid rig-twin add fridge cooling-unit --source scavenged --installed 2024-05-01 --life-months 60 --service-months 12")
            part = rig_twin.add_part(
                root,
                args.args[0],
                args.args[1],
                source=args.source,
                installed_on=args.installed,
                expected_life_months=args.life_months,
                service_interval_months=args.service_months,
                note=args.note,
            )
            _print(args, part, [f"Part saved: {part['id']} ({part['source_label']}). Run offgrid rig-twin status to see predictions."])
            return 0
        if args.action == "service":
            if not args.args:
                raise Round6Error("give PART_ID: offgrid rig-twin service PART_ID --date YYYY-MM-DD --note '...'")
            result = rig_twin.record_service(root, args.args[0], date=args.date or None, kind=args.kind, note=args.note)
            _print(args, result, [f"Service recorded for {result['part_id']} on {result['service']['date']} ({result['service_count']} total)."])
            return 0
    except (Round6Error, ValueError) as exc:
        return _fail("Rig Health Twin", exc, args.json)
    return 2


def _doctor_report_lines(report: Dict[str, Any]) -> List[str]:
    counts = report.get("counts") or {}
    lines = [
        "OffGrid Doctor's Bag report",
        f"Generated: {report.get('generated_at', '')}",
        f"Read-only check. OK: {counts.get('ok', 0)}  WARN: {counts.get('warn', 0)}  FAIL: {counts.get('fail', 0)}",
    ]
    if report.get("checked_folder"):
        lines.append("Checked folder: " + str(report["checked_folder"]))
    for row in report.get("checks") or []:
        lines.append(f"[{str(row.get('status', '')).upper()}] {row.get('id')}: {row.get('detail')}")
        if row.get("next_step"):
            lines.append("   Next step: " + str(row["next_step"]))
    lines.append("")
    lines.append(str(report.get("note") or ""))
    return lines


def cmd_doctor_bag(args: Any) -> int:
    root = _workspace(args)
    try:
        if args.action == "build":
            if not args.args:
                raise Round6Error("give a new folder for the bag: offgrid doctor-bag build /media/USB/offgrid-doctor-bag")
            result = doctor_bag.build_bag(root, args.args[0], label=args.label)
            _print(args, result, doctor_bag.format_build(result))
            return 0
        if args.action == "verify":
            if not args.args:
                raise Round6Error("give the bag folder: offgrid doctor-bag verify BAG_FOLDER")
            report = doctor_bag.verify_bag(args.args[0])
            _print(args, report, doctor_bag.format_verify(report))
            return 0 if report["ok"] else 1
        if args.action == "run":
            if not args.args:
                raise Round6Error("give the bag folder: offgrid doctor-bag run BAG_FOLDER [--check-dir FOLDER]")
            result = doctor_bag.run_diagnostics(args.args[0], check_dir=args.check_dir, output=args.output)
            _print(args, result, _doctor_report_lines(result["report"]))
            return 0 if (result.get("report") or {}).get("counts", {}).get("fail", 0) == 0 else 1
    except (Round6Error, ValueError) as exc:
        return _fail("Doctor's Bag", exc, args.json)
    return 2


def _alerts_from_args(args: Any) -> List[Dict[str, Any]]:
    if str(args.alerts_file or "").strip():
        raw = json.loads(Path(args.alerts_file).expanduser().read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw = raw.get("alerts")
        if not isinstance(raw, list):
            raise Round6Error("alerts file must contain a JSON list of alerts")
        return raw
    if str(args.hub_url or "").strip():
        from . import meshtastic

        token_env = str(args.hub_token_env or "").strip()
        token = os.environ.get(token_env, "") if token_env else ""
        state = meshtastic.read_hub_state(args.hub_url, token=token)
        return meshtastic.alerts_from_hub_state(state, source="rv-hub")
    raise Round6Error("give --alerts-file FILE or --hub-url http://127.0.0.1:8787 to record alerts")


def cmd_neighborhood_watch(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        if action == "status":
            report = neighborhood_watch.status(root)
            _print(args, report, neighborhood_watch.format_status(report))
            return 0
        if action == "enable":
            if not args.args:
                raise Round6Error("give a coarse area label, not an address: offgrid neighborhood-watch enable \"North ridge\" --consent")
            result = neighborhood_watch.enable(root, args.args[0], consent=bool(args.consent))
            _print(args, result, [result["message"]])
            return 0
        if action == "disable":
            result = neighborhood_watch.disable(root)
            _print(args, result, [result["message"]])
            return 0
        if action == "record":
            alerts = _alerts_from_args(args)
            result = neighborhood_watch.ingest_alerts(root, alerts)
            _print(args, result, [f"Recorded patterns for {result['alerts_counted']} alert(s). {result['note']}"])
            return 0
        if action == "bulletin":
            bulletin = neighborhood_watch.build_bulletin(root, hours=args.hours)
            _print(args, bulletin, neighborhood_watch.format_bulletin(bulletin))
            return 0
        if action == "receive":
            path = args.bulletin_file or (args.args[0] if args.args else "")
            if not path:
                raise Round6Error("give a neighbor bulletin JSON file: offgrid neighborhood-watch receive FILE")
            result = neighborhood_watch.receive_bulletin(root, Path(path).expanduser().read_text(encoding="utf-8"))
            _print(args, result, [f"Received bulletin saved with {len(result['patterns'])} pattern(s). {result['note']}"])
            return 0
        if action == "summary":
            report = neighborhood_watch.summary(root)
            _print(args, report, neighborhood_watch.format_summary(report))
            return 0
    except (Round6Error, ValueError, OSError) as exc:
        return _fail("Neighborhood Watch", exc, args.json)
    return 2


def cmd_fuel_prophet(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        if action == "list":
            rows = fuel_prophet.list_tanks(root)
            lines = [f"Fuel tanks: {len(rows)}"]
            for row in rows:
                latest = row.get("latest_reading")
                lines.append(
                    f"  {row['id']}: {row['name']} ({row['fuel_label']}, {row['capacity']} {row['unit']}, reserve {row['reserve_level']}) - "
                    f"{row['reading_count']} reading(s)" + (f", latest {latest['level']} {row['unit']} at {latest['at']}" if latest else "")
                )
            _print(args, rows, lines)
            return 0
        if action == "add-tank":
            if not args.args:
                raise Round6Error("give the tank name: offgrid fuel-prophet add-tank NAME --fuel propane --capacity 20 --unit lb")
            tank = fuel_prophet.add_tank(
                root, args.args[0], fuel_type=args.fuel, capacity=args.capacity, unit=args.unit,
                reserve_level=args.reserve, plan_ahead_days=args.plan_ahead, refill_lead_days=args.refill_lead,
            )
            _print(args, tank, [f"Tank saved: {tank['id']} ({tank['fuel_label']}, {tank['capacity']} {tank['unit']})."])
            return 0
        if action == "reading":
            if not args.args:
                raise Round6Error("give TANK_ID and LEVEL: offgrid fuel-prophet reading TANK_ID LEVEL [--at DATE]")
            level = args.args[1] if len(args.args) > 1 else args.level
            if level in (None, ""):
                raise Round6Error("give a level reading")
            result = fuel_prophet.record_reading(root, args.args[0], level, at=args.at or None, note=args.note)
            _print(args, result, [result["message"] + f" Tank {result['tank_id']}, {result['reading_count']} reading(s)."])
            return 0
        if action == "estimate":
            report = fuel_prophet.estimate(root, args.args[0] if args.args else None)
            _print(args, report, fuel_prophet.format_estimate(report))
            return 0
    except (Round6Error, ValueError) as exc:
        return _fail("Fuel Prophet", exc, args.json)
    return 2


def cmd_apprentice_exchange(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        if action == "status":
            report = apprentice_exchange.status(root, args.args[0] if args.args else "")
            _print(args, report, apprentice_exchange.format_status(report))
            return 0
        if action == "add-member":
            if not args.args:
                raise Round6Error("give the member name: offgrid apprentice-exchange add-member NAME --role learner --skills ...")
            member = apprentice_exchange.add_member(root, args.args[0], role=args.role, skills=args.skills, mesh_id=args.mesh_id)
            _print(args, member, [f"Member saved: {member['name']} ({member['id']}, {member['role']})."])
            return 0
        if action == "offer":
            if len(args.args) < 2:
                raise Round6Error("give LEARNER MENTOR and skills: offgrid apprentice-exchange offer LEARNER MENTOR --skills first-aid")
            skills = args.args[2] if len(args.args) > 2 else args.skills
            result = apprentice_exchange.offer_pairing(root, args.args[0], args.args[1], skills)
            _print(args, result, [result["message"], "  Mesh invite: " + result["mesh_invite"], *safety_cards.format_card(result["safety"])])
            return 0
        if action == "accept":
            if not args.args:
                raise Round6Error("give PAIRING_ID and --mentor MEMBER_ID")
            result = apprentice_exchange.accept_pairing(root, args.args[0], mentor=args.mentor)
            _print(args, result, [result["message"]])
            return 0
        if action == "revoke":
            if not args.args:
                raise Round6Error("give PAIRING_ID")
            result = apprentice_exchange.revoke_pairing(root, args.args[0], actor=args.actor)
            _print(args, result, [result["message"]])
            return 0
        if action == "plan":
            if not args.args:
                raise Round6Error("give PAIRING_ID and --topics ID,ID")
            result = apprentice_exchange.set_lesson_plan(root, args.args[0], topic_ids=_comma(args.topics), goals=args.goals)
            plan = result["pairing"]["lesson_plan"]
            _print(args, result, [result["message"], "  Topics: " + ", ".join(plan["topic_ids"]), "  Handouts: " + ", ".join(plan["reference_commands"])])
            return 0
        if action == "sign-off":
            if not args.args:
                raise Round6Error("give PAIRING_ID and --skill SKILL --safety-card CARD --mentor-confirmed --learner-confirmed")
            result = apprentice_exchange.sign_off(
                root, args.args[0], skill=args.skill, mentor_confirmed=bool(args.mentor_confirmed),
                learner_confirmed=bool(args.learner_confirmed), safety_card_id=args.safety_card, note=args.note, on=args.on or None,
            )
            _print(args, result, [result["message"]])
            return 0
        if action == "swap":
            if not args.args:
                raise Round6Error("give PAIRING_ID and --teacher ID --learner ID --skill SKILL --hours N --mentor-confirmed --learner-confirmed")
            result = apprentice_exchange.record_swap(
                root, args.args[0], teacher=args.teacher, learner=args.learner, skill=args.skill, hours=args.hours,
                mentor_confirmed=bool(args.mentor_confirmed), learner_confirmed=bool(args.learner_confirmed), on=args.on or None,
            )
            _print(args, result, [result["message"]])
            return 0
        if action == "credits":
            report = apprentice_exchange.credits_summary(root)
            lines = [f"Skill-swap credit entries: {report['entries']}"] + [
                f"  {row['name']}: taught {row['taught_hours']} h, learned {row['learned_hours']} h" for row in report["members"]
            ] + [f"  {report['note']}"]
            _print(args, report, lines)
            return 0
    except (Round6Error, ValueError) as exc:
        return _fail("Apprentice Exchange", exc, args.json)
    return 2


def cmd_blackout_radio(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        if action == "status":
            report = blackout_radio.status(root)
            _print(args, report, blackout_radio.format_status(report))
            return 0
        if action == "enable":
            result = blackout_radio.enable(root, station_name=args.station, consent=bool(args.consent), schedule=args.schedule, max_chars=args.max_chars)
            _print(args, result, [result["message"]])
            return 0
        if action == "disable":
            result = blackout_radio.disable(root)
            _print(args, result, [result["message"]])
            return 0
        if action == "outage":
            value = (args.args[0] if args.args else "").strip().lower()
            if value not in ("on", "off"):
                raise Round6Error("use: offgrid blackout-radio outage on   or   offgrid blackout-radio outage off")
            result = blackout_radio.set_outage(root, value == "on")
            _print(args, result, [result["message"]])
            return 0
        if action == "add-item":
            if len(args.args) < 2:
                raise Round6Error("give SECTION and TEXT: offgrid blackout-radio add-item roads \"Main street open\"")
            result = blackout_radio.add_item(root, args.args[0], " ".join(args.args[1:]), expires_at=args.expires or None, source=args.source)
            _print(args, result, [result["message"]])
            return 0
        if action == "bulletin":
            result = blackout_radio.build_bulletin(root, force=bool(args.force))
            _print(args, result, blackout_radio.format_bulletin(result))
            return 0
    except (Round6Error, ValueError) as exc:
        return _fail("Blackout Radio Hour", exc, args.json)
    return 2


def cmd_water_harvest(args: Any) -> int:
    _workspace(args)
    try:
        report = water_harvest.plan_harvest(
            roof_length=args.roof_length,
            roof_width=args.roof_width,
            roof_unit=args.roof_unit,
            rainfall=args.rainfall,
            rainfall_unit=args.rainfall_unit,
            rain_events=args.events,
            runoff_coefficient=args.runoff,
            filter_efficiency=args.filter_eff,
            first_flush_mm=args.first_flush,
            daily_use=args.daily_use,
            volume_unit=args.volume_unit,
            tank_size=args.tank_size,
            barrel_size=args.barrel_size,
            storage_days=args.storage_days,
        )
        _print(args, report, water_harvest.format_plan(report))
        return 0
    except (Round6Error, ValueError) as exc:
        return _fail("Water Harvesting Optimizer", exc, args.json)


def cmd_legacy(args: Any) -> int:
    root = _workspace(args)
    owner = bool(args.i_am_the_owner)
    try:
        action = args.action
        if action == "status":
            report = legacy_mode.status(root)
            _print(args, report, legacy_mode.format_status(report))
            return 0
        if action == "configure":
            result = legacy_mode.configure(
                root,
                owner_name=args.owner_name,
                helper_contact=args.helper_contact,
                incapacity_instructions=args.incapacity_notes,
                data_recipient=args.data_recipient,
                backup_location=args.backup_location,
                phrase_location=args.phrase_location,
                include=args.include,
                system_transfer_notes=args.transfer_notes,
                owner_confirmed=owner,
            )
            _print(args, result, [result["message"], *legacy_mode.format_status(legacy_mode.status(root))[1:]])
            return 0
        if action == "activate":
            result = legacy_mode.activate(root, owner_confirmed=owner)
            _print(args, result, [result["message"]])
            return 0
        if action == "revoke":
            result = legacy_mode.revoke(root)
            _print(args, result, [result["message"]])
            return 0
        if action == "add-story":
            result = legacy_mode.add_story(root, args.title, args.body, told_on=args.told_on or None, owner_confirmed=owner)
            _print(args, result, [result["message"]])
            return 0
        if action == "add-transfer":
            result = legacy_mode.add_transfer_item(root, system=args.system, handover_to=args.handover_to, notes=args.note, owner_confirmed=owner)
            _print(args, result, [result["message"]])
            return 0
        if action == "show":
            handover = legacy_mode.build_handover(root, trusted=bool(args.for_trusted_person), owner_confirmed=owner)
            _print(args, handover, legacy_mode.format_handover(handover))
            return 0
        if action == "export":
            if not args.args:
                raise Round6Error("give a NEW folder: offgrid legacy export NEW_FOLDER --i-am-the-owner (or --for-trusted-person while active)")
            result = legacy_mode.export_handover(root, args.args[0], trusted=bool(args.for_trusted_person), owner_confirmed=owner)
            _print(args, result, [result["message"], f"  Folder: {result['export_dir']}", "  Files: " + ", ".join(result["files"])])
            return 0
    except (Round6Error, ValueError) as exc:
        return _fail("Legacy Mode", exc, args.json)
    return 2


def cmd_safety_card(args: Any) -> int:
    try:
        if args.action == "list":
            cards = [
                {"id": card_id, "title": safety_cards.SAFETY_CARDS[card_id]["title"], "stop_line": safety_cards.SAFETY_CARDS[card_id]["stop_line"]}
                for card_id in safety_cards.card_ids()
            ]
            lines = [f"Safety cards: {len(cards)}"] + [f"  {item['id']}: {item['title']}" for item in cards]
            _print(args, cards, lines)
            return 0
        if not args.card_id:
            raise Round6Error("give a card id: offgrid safety-card show propane")
        card = safety_cards.get_card(args.card_id)
        _print(args, card, safety_cards.format_card(card))
        return 0
    except (Round6Error, ValueError) as exc:
        return _fail("Safety card", exc, args.json)


HANDLERS = {
    "kit-graduation": cmd_kit_graduation,
    "scavenger-route": cmd_scavenger_route,
    "rig-twin": cmd_rig_twin,
    "doctor-bag": cmd_doctor_bag,
    "neighborhood-watch": cmd_neighborhood_watch,
    "fuel-prophet": cmd_fuel_prophet,
    "apprentice-exchange": cmd_apprentice_exchange,
    "blackout-radio": cmd_blackout_radio,
    "water-harvest": cmd_water_harvest,
    "legacy": cmd_legacy,
    "safety-card": cmd_safety_card,
}
