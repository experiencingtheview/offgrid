"""CLI parsers and handlers for the round fifteen phone-hub follow-ups."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import (
    health_dashboard,
    house_narrator,
    phone_hub,
    pocket_apprentice,
    rig_watcher,
    round15_common,
    salvage_scanner,
    safety_cards,
    unboxing,
    voice,
)
from .round15_common import Round15Error


def _workspace(args: Any) -> Path:
    root = Path(getattr(args, "workspace", ".") or ".").expanduser().resolve()
    if not root.is_dir():
        raise Round15Error(f"workspace does not exist: {root}")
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


def _comma(value: Any) -> List[str]:
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def _as_of(args: Any) -> Optional[datetime]:
    value = str(getattr(args, "as_of", "") or "").strip()
    if not value:
        return None
    return round15_common.parse_datetime(value, "as of")


def add_parsers(subparsers: Any, add_common: Any) -> None:
    narrator = subparsers.add_parser(
        "house-narrator", help="Talk to Your House: prioritized plain-speech status narrator"
    )
    narrator.add_argument("action", choices=["narrate", "status"], nargs="?", default="narrate")
    narrator.add_argument("--max-items", default=3, help="how many spoken items to read, 1 to 6")
    narrator.add_argument("--speak", action="store_true", help="speak the short plain text with the local voice engine")
    narrator.add_argument("--hub-url", default="", help="optional local RV Hub URL for health checks (blank skips network)")
    narrator.add_argument("--hub-token-env", default="", metavar="NAME", help="env var holding an optional hub token")
    narrator.add_argument("--gateway", default="", help="optional gateway address for the health check")
    narrator.add_argument("--no-health", action="store_true", help="skip the health dashboard and narrate local modules only")
    narrator.add_argument("--json", action="store_true")
    add_common(narrator, include_verify=False)

    hub = subparsers.add_parser(
        "phone-hub", help="Phone Hub architecture: local Wi-Fi role, NPU heat duty cycle, battery UPS watch, model tests"
    )
    hub.add_argument(
        "action",
        choices=["configure", "status", "npu-schedule", "npu-read", "battery-watch", "record-test", "zigbee", "gate"],
    )
    hub.add_argument("args", nargs="*", help="configure/record-test: PHONE MODEL; npu-read: TEMP_C; gate: FEATURE")
    hub.add_argument("--phone-label", default="", help="short label for this phone")
    hub.add_argument("--own-wifi-ssid", default="", help="name of the OffGrid-owned local Wi-Fi network (no password)")
    hub.add_argument("--wifi-secured", action="store_true", help="confirm the local Wi-Fi network uses a password set in phone settings")
    hub.add_argument("--docked", action="store_true", help="phone is docked and dock power is connected")
    hub.add_argument("--meshtastic-long-range", action="store_true", help="optional Meshtastic long-range link is part of this hub")
    hub.add_argument("--charge-limit", default=80, help="battery charge limit advice, 50 to 100 percent")
    hub.add_argument("--work", default=20, help="NPU work burst in seconds")
    hub.add_argument("--ran", default=0, help="npu-read: seconds the last NPU burst actually ran (default 0)")
    hub.add_argument("--rest", default=60, help="NPU rest time in seconds")
    hub.add_argument("--max-temp", default=40, help="NPU heat limit in C, 35 to 50")
    hub.add_argument("--temp", default=None, help="phone or battery temperature in C")
    hub.add_argument("--charge", default=None, help="battery charge percent")
    hub.add_argument("--health", default=None, help="battery health percent")
    hub.add_argument("--power-out", action="store_true", help="dock power is out and the phone is on UPS battery")
    hub.add_argument("--drain", default=None, help="battery drain percent per hour while on UPS")
    hub.add_argument("--tests", default="", help="comma list: local_wifi,camera_npu,docked_power,battery_ups,meshtastic,heat_soak")
    hub.add_argument("--passed", action="store_true", help="the real model test passed")
    hub.add_argument("--failed", action="store_true", help="the real model test failed")
    hub.add_argument("--notes", default="", help="what you saw during the test")
    hub.add_argument("--tested-on", default="", help="date YYYY-MM-DD the real test ran")
    hub.add_argument("--firmware", default="", help="phone firmware or build label")
    hub.add_argument("--feature", default="", help="gate: camera, vision, npu, meshtastic, zigbee, voice, or battery")
    hub.add_argument("--simulation", action="store_true", help="gate: check simulated camera use")
    hub.add_argument("--json", action="store_true")
    add_common(hub, include_verify=False)

    unbox = subparsers.add_parser(
        "unboxing", help="Unboxing: ten-minute guided discovery with QR pairing, voice intro, and hub-model test"
    )
    unbox.add_argument("action", choices=["plan", "start", "status", "step", "intro", "qr"], nargs="?", default="status")
    unbox.add_argument("args", nargs="*", help="step: STEP_ID; start: optional owner name")
    unbox.add_argument("--step", default="", help="step id for step action")
    unbox.add_argument("--owner-name", default="", help="optional name for the guide")
    unbox.add_argument("--note", default="", help="short note for a completed step")
    unbox.add_argument("--pair-url", default="", help="one-time local pairing link from OffGrid Studio")
    unbox.add_argument("--base-url", default="", help="local Studio URL to encode in the QR code")
    unbox.add_argument("--output", default="", help="new file path for the QR SVG (never overwrites)")
    unbox.add_argument("--speak", action="store_true", help="play the intro with the local voice engine when available")
    unbox.add_argument("--as-of", default="", help="optional date or ISO time for status or completed steps")
    unbox.add_argument("--json", action="store_true")
    add_common(unbox, include_verify=False)

    pocket = subparsers.add_parser(
        "pocket-apprentice", help="Apprentice in Your Pocket: camera and voice repair coach with honesty and safety gates"
    )
    pocket.add_argument("action", choices=["start", "acknowledge", "photo", "check", "confirm", "close", "status"])
    pocket.add_argument("args", nargs="*", help="start: SYMPTOM; photo: FILE; check: FINDING OBSERVED; confirm: FINDING")
    pocket.add_argument("--symptom", default="", help="triage symptom for start")
    pocket.add_argument("--machine", default="", help="machine name or label")
    pocket.add_argument("--description", default="", help="short description of what you see or hear")
    pocket.add_argument("--labels", default="", help="comma list of supplied labels, e.g. loose_part,damaged_cord")
    pocket.add_argument("--prediction", default="", help="finding label for a guided check")
    pocket.add_argument("--observed", default="", help="yes or no for a guided check")
    pocket.add_argument("--photo-hash", default="", help="optional saved photo hash for a check")
    pocket.add_argument("--note", default="", help="short note")
    pocket.add_argument("--simulation", action="store_true", help="simulate camera labels; marked simulated everywhere")
    pocket.add_argument("--as-of", default="", help="optional date or ISO time")
    pocket.add_argument("--json", action="store_true")
    add_common(pocket, include_verify=False)

    salvage = subparsers.add_parser(
        "salvage-scanner", help="Salvage Scanner: AR labels with confidence, guided tests, and sourced dated price ranges"
    )
    salvage.add_argument(
        "action", choices=["assess", "price-add", "prices", "price-range", "plan", "history"]
    )
    salvage.add_argument("args", nargs="*", help="assess/plan: ITEM CONDITION PASS; price-add: ITEM LOW HIGH; price-range: ITEM")
    salvage.add_argument("--labels", default="", help="comma list of supplied AR labels")
    salvage.add_argument("--notes", default="", help="short note")
    salvage.add_argument("--simulation", action="store_true", help="simulate camera labels; marked simulated everywhere")
    salvage.add_argument("--source-url", default="", help="https source link for a recorded price range")
    salvage.add_argument("--checked-on", default="", help="date YYYY-MM-DD you checked the price source")
    salvage.add_argument("--condition", default="", help="condition for the price entry")
    salvage.add_argument("--currency", default="USD", help="three-letter currency code")
    salvage.add_argument("--price-item", default="", help="optional separate item name for the price lookup")
    salvage.add_argument("--as-of", default="", help="optional date or ISO time")
    salvage.add_argument("--json", action="store_true")
    add_common(salvage, include_verify=False)

    rig = subparsers.add_parser(
        "rig-watcher", help="Rig That Watches Itself: staged observe, camera/light/alert, then geofence-limited track"
    )
    rig.add_argument(
        "action", choices=["configure", "status", "stage", "law-check", "consent", "revoke", "event"]
    )
    rig.add_argument("args", nargs="*", help="stage: STAGE; law-check: optional URL; event: CAMERA KIND")
    rig.add_argument("--stage", default="", help="observe, alerts_light, or light_track")
    rig.add_argument("--cameras", default="cam-front,cam-rear", help="comma list of at least two camera ids")
    rig.add_argument("--center-lat", default=None, help="geofence center latitude")
    rig.add_argument("--center-lon", default=None, help="geofence center longitude")
    rig.add_argument("--radius-m", default=30, help="geofence radius in metres, 5 to 100")
    rig.add_argument("--light-name", default="porch-light", help="light label used in planned light actions")
    rig.add_argument("--retention-days", default=30, help="local event retention note in days, 1 to 90")
    rig.add_argument("--source-url", default="", help="https link to current official camera and privacy rules")
    rig.add_argument("--checked-on", default="", help="date YYYY-MM-DD you checked the rules")
    rig.add_argument("--confirmed", action="store_true", help="confirm you checked current local camera, privacy, light, and recording rules")
    rig.add_argument("--enable", action="store_true", help="grant explicit consent for active stages")
    rig.add_argument("--disable", action="store_true", help="revoke consent")
    rig.add_argument("--note", default="", help="short consent note or event note")
    rig.add_argument("--camera", default="", help="camera id for an event")
    rig.add_argument("--kind", default="", help="event kind: person, vehicle, animal, unknown, or motion")
    rig.add_argument("--at", default="", help="event date or ISO time")
    rig.add_argument("--lat", default=None, help="event latitude")
    rig.add_argument("--lon", default=None, help="event longitude")
    rig.add_argument("--simulation", action="store_true", help="simulate camera events; marked simulated everywhere")
    rig.add_argument("--as-of", default="", help="optional date or ISO time for status")
    rig.add_argument("--json", action="store_true")
    add_common(rig, include_verify=False)


def cmd_house_narrator(args: Any) -> int:
    root = _workspace(args)
    try:
        if args.action == "status":
            report = house_narrator.status(root)
            last = report.get("last")
            if last:
                lines = [
                    "Talk to Your House: last narration",
                    f"Saved: {last['created_at']}  |  {last['headline']}  |  spoken: {'yes' if last.get('spoken') else 'no'}",
                    "Plain speech: " + str(last.get("speech_text") or ""),
                ]
            else:
                lines = [str(report.get("message") or "No house narration saved yet.")]
            _print(args, report, lines)
            return 0
        health_report = None
        if not args.no_health:
            from .config import load_config

            token_env = str(getattr(args, "hub_token_env", "") or "").strip()
            hub_token = os.environ.get(token_env, "") if token_env else ""
            health_report = health_dashboard.build_health_report(
                load_config(root),
                root,
                hub_url=str(args.hub_url or ""),
                hub_token=hub_token,
                gateway=str(args.gateway or ""),
                auto_hub=False,
            )
        record = house_narrator.narrate(
            root,
            health_report=health_report,
            max_items=args.max_items,
            speak=bool(args.speak),
            now=_as_of(args),
        )
        _print(args, record, house_narrator.format_narration(record))
        return 0
    except (Round15Error, ValueError, OSError) as exc:
        return _fail("Talk to Your House", exc, args.json)
    return 2


def cmd_phone_hub(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "configure":
            model = positional[0] if positional else args.model
            result = phone_hub.configure(
                root,
                model,
                docked=bool(args.docked),
                own_wifi_ssid=args.own_wifi_ssid,
                wifi_secured=bool(args.wifi_secured),
                meshtastic_long_range=bool(args.meshtastic_long_range),
                charge_limit_pct=args.charge_limit,
                phone_label=args.phone_label,
            )
            _print(args, result, [result["message"]] + ["  - " + note for note in result["notes"]] + [result["zigbee"]["reason"]])
            return 0
        if action == "status":
            report = phone_hub.status(root)
            _print(args, report, phone_hub.format_status(report))
            return 0
        if action == "npu-schedule":
            result = phone_hub.npu_schedule(root, args.work, args.rest, max_temp_c=args.max_temp)
            _print(args, result, [result["message"], result["note"]])
            return 0
        if action == "npu-read":
            temp = positional[0] if positional else args.temp
            if temp in (None, ""):
                raise Round15Error("give a temperature in C: offgrid phone-hub npu-read 38")
            result = phone_hub.record_npu(root, temp, ran_for_seconds=args.ran, now=_as_of(args))
            _print(args, result, [f"NPU reading: {result['action']}. {result['plain']}", "Next: " + result["next_step"]])
            return 0
        if action == "battery-watch":
            if args.charge is None or args.health is None or args.temp is None:
                raise Round15Error("give --charge, --health, and --temp: offgrid phone-hub battery-watch --charge 80 --health 92 --temp 32")
            result = phone_hub.battery_watch(
                root,
                args.charge,
                args.health,
                args.temp,
                power_out=bool(args.power_out),
                drain_pct_per_hour=args.drain,
            )
            lines = [f"Battery watch: {result['overall'].upper()}"]
            for finding in result["findings"]:
                lines.append(f"  [{finding['level'].upper()}] {finding['plain']} Next: {finding['next_step']}")
            lines.append(result["note"])
            _print(args, result, lines)
            return 0
        if action == "record-test":
            model = positional[0] if positional else args.model
            if args.passed and args.failed:
                raise Round15Error("choose either --passed or --failed, not both")
            if not args.passed and not args.failed:
                raise Round15Error("choose --passed or --failed so the real test result is clear")
            result = phone_hub.record_model_test(
                root,
                model,
                tests=_comma(args.tests),
                passed=bool(args.passed),
                notes=args.notes,
                tested_on=args.tested_on or None,
                firmware=args.firmware,
            )
            _print(args, result, [result["message"], "Hub mode: " + ("READY" if result["hub_mode"]["ready"] else "BLOCKED") + " - " + result["hub_mode"]["reason"], result["note"]])
            return 0
        if action == "zigbee":
            from . import safety_cards as cards

            report = phone_hub.zigbee_status(root)
            lines = [f"Zigbee from phone: {'GATED' if report['gated'] else 'available'}", report["reason"], "Next: " + report["next_step"]]
            for line in cards.format_card(cards.get_card("electrical")):
                lines.append(line)
            _print(args, report, lines)
            return 0
        if action == "gate":
            feature = args.feature or (positional[0] if positional else "")
            if not feature:
                raise Round15Error("give a feature: offgrid phone-hub gate camera --simulation")
            result = phone_hub.feature_gate(root, feature, simulation=bool(args.simulation))
            lines = [f"Feature {feature}: {'ALLOWED' if result.get('allowed') else 'BLOCKED'} - {result.get('reason', '')}"]
            _print(args, result, lines)
            return 0
    except (Round15Error, ValueError, OSError) as exc:
        return _fail("Phone Hub", exc, args.json)
    return 2


def cmd_unboxing(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "plan":
            report = unboxing.plan()
            lines = [f"Unboxing guided discovery: {report['duration_minutes']} minutes ({report['duration_seconds']} s)"]
            for index, step in enumerate(report["steps"], 1):
                lines.append(f"  {index}. [{step['seconds']} s] {step['title']}: {step['detail']}")
            lines.append(report["note"])
            _print(args, report, lines)
            return 0
        if action == "start":
            owner = args.owner_name or (" ".join(positional) if positional else "")
            result = unboxing.start(root, owner_name=owner, now=_as_of(args))
            lines = [result["message"], "Next: " + str(result["plan"]["steps"][0]["detail"])]
            for card_line in safety_cards.format_card(result["safety"]):
                lines.append(card_line)
            _print(args, result, lines)
            return 0
        if action == "status":
            report = unboxing.status(root, now=_as_of(args))
            _print(args, report, unboxing.format_status(report))
            return 0
        if action == "step":
            step_id = args.step or (positional[0] if positional else "")
            if not step_id:
                raise Round15Error("give a step id: offgrid unboxing step local_wifi")
            result = unboxing.complete_step(root, step_id, note=args.note, now=_as_of(args))
            _print(args, result, unboxing.format_step_result(result))
            return 0
        if action == "intro":
            result = unboxing.voice_intro(root, speak=bool(args.speak))
            lines = [result["message"], "Intro script:", result["script"]]
            if result.get("speak_message"):
                lines.append("Voice: " + result["speak_message"])
            _print(args, result, lines)
            return 0
        if action == "qr":
            result = unboxing.qr(root, pair_url=args.pair_url, base_url=args.base_url, output=args.output)
            lines = [result["message"], "Local link: " + result["url"]]
            if result.get("qr_file"):
                lines.append("QR image saved: " + result["qr_file"])
            else:
                lines.append("Pass --output FILE.svg to save the QR image.")
            lines.append(result["note"])
            _print(args, result, lines)
            return 0
    except (Round15Error, ValueError, OSError) as exc:
        return _fail("Unboxing", exc, args.json)
    return 2


def cmd_pocket_apprentice(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "start":
            symptom = args.symptom or (positional[0] if positional else "")
            if not symptom:
                raise Round15Error("give a symptom: offgrid pocket-apprentice start fuel_smell --machine \"Generator\"")
            result = pocket_apprentice.start(
                root, symptom, machine=args.machine, description=args.description,
                simulation=bool(args.simulation), now=_as_of(args),
            )
            lines = [
                result["message"],
                f"Decision: {result['decision']} - {result['reason']}",
                "First action: " + result["first_action"],
                "Safety gates:",
            ] + ["  - " + gate for gate in result["safety_gates"]] + [result["stop_line"]]
            for card_line in safety_cards.format_card(result["safety"]):
                lines.append(card_line)
            _print(args, result, lines)
            return 0
        if action == "acknowledge":
            result = pocket_apprentice.acknowledge_safety(root, note=args.note, now=_as_of(args))
            _print(args, result, [result["message"], result["stop_line"]])
            return 0
        if action == "photo":
            if not positional:
                raise Round15Error("give a local PNG or JPEG file: offgrid pocket-apprentice photo ~/photo.jpg --labels loose_part")
            result = pocket_apprentice.analyze_image(
                root, positional[0], labels=args.labels, simulation=bool(args.simulation), now=_as_of(args)
            )
            lines = [
                result["message"],
                f"Saved metadata: sha256 {result['sha256']}, {result['bytes']} bytes, format {result['format']}",
                "Labels: " + (", ".join(result["label_titles"]) or "none"),
                f"Confidence ceiling: {int(result['confidence_ceiling'] * 100)}%",
                result["note"],
            ]
            _print(args, result, lines)
            return 0
        if action == "check":
            prediction = args.prediction or (positional[0] if positional else "")
            observed = args.observed or (positional[1] if len(positional) > 1 else "")
            if not prediction or not observed:
                raise Round15Error("give FINDING and OBSERVED: offgrid pocket-apprentice check loose_part yes")
            result = pocket_apprentice.record_check(
                root, prediction, observed, note=args.note, photo_hash=args.photo_hash, now=_as_of(args)
            )
            lines = [
                result["message"],
                f"Finding: {result['finding']['label']} | confidence {int(result['finding']['confidence'] * 100)}% | agreeing checks {result['finding']['stability']} | confirmed {'yes' if result['finding']['confirmed'] else 'no'}",
                result["confidence_note"],
            ]
            _print(args, result, lines)
            return 0
        if action == "confirm":
            finding = positional[0] if positional else ""
            if not finding:
                raise Round15Error("give a finding label: offgrid pocket-apprentice confirm loose_part")
            result = pocket_apprentice.confirm(root, finding, now=_as_of(args))
            confirmation = result["confirmation"]
            lines = [
                result["message"],
                f"Confidence: {confirmation['confidence_percent']}% ({confirmation['stability']} agreeing checks). This is a guided finding, not a certified diagnosis.",
                "Safe steps:",
            ] + ["  - " + step for step in confirmation["safe_steps"]] + [confirmation["decision_plain"], confirmation["next_step"], confirmation["stop_line"]]
            for card_line in safety_cards.format_card(result["safety"]):
                lines.append(card_line)
            _print(args, result, lines)
            return 0
        if action == "close":
            result = pocket_apprentice.close_session(root, now=_as_of(args))
            _print(args, result, [result["message"]])
            return 0
        if action == "status":
            report = pocket_apprentice.status(root)
            if report.get("session"):
                lines = pocket_apprentice.format_session(report["session"])
            else:
                lines = [str(report.get("message") or "No repair session yet.")]
            _print(args, report, lines)
            return 0
    except (Round15Error, ValueError, OSError) as exc:
        return _fail("Apprentice in Your Pocket", exc, args.json)
    return 2


def cmd_salvage_scanner(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "assess":
            if len(positional) < 3:
                raise Round15Error("give ITEM, CONDITION, and PASS: offgrid salvage-scanner assess \"Copper pipe\" \"clean\" scrap --labels metal_part --simulation")
            result = salvage_scanner.assess(
                root, positional[0], positional[1], positional[2], labels=args.labels,
                notes=args.notes, simulation=bool(args.simulation), now=_as_of(args),
            )
            _print(args, result, salvage_scanner.format_assessment(result))
            return 0
        if action == "price-add":
            if len(positional) < 3 or not args.source_url or not args.checked_on:
                raise Round15Error("give ITEM, LOW, HIGH, --source-url, and --checked-on: offgrid salvage-scanner price-add \"Copper pipe\" 1.5 2.2 --source-url https://... --checked-on YYYY-MM-DD")
            result = salvage_scanner.add_price(
                root, positional[0], positional[1], positional[2], args.source_url, args.checked_on,
                condition=args.condition, currency=args.currency, now=_as_of(args),
            )
            lines = [result["message"], f"Source: {result['price']['source_url']}"]
            _print(args, result, lines)
            return 0
        if action == "prices":
            report = salvage_scanner.prices(root, positional[0] if positional else "", now=_as_of(args))
            _print(args, report, salvage_scanner.format_prices(report))
            return 0
        if action == "price-range":
            if not positional:
                raise Round15Error("give ITEM: offgrid salvage-scanner price-range \"Copper pipe\"")
            report = salvage_scanner.price_range(root, positional[0], now=_as_of(args))
            lines = [f"Sourced price range for {report['item']}: {report['range_text']} (as of {report['as_of']})"]
            for source in report["sources"]:
                lines.append(f"  Source: {source['url']} (checked {source['checked_on']})")
            if report.get("stale_count"):
                lines.append(f"  {report['stale_count']} stale range(s) were not used.")
            lines.append(report["note"])
            lines.append(report["stop_line"])
            _print(args, report, lines)
            return 0
        if action == "plan":
            if len(positional) < 3:
                raise Round15Error("give ITEM, CONDITION, and PASS: offgrid salvage-scanner plan \"Copper pipe\" \"clean\" scrap --labels metal_part --simulation")
            result = salvage_scanner.plan(
                root, positional[0], positional[1], positional[2], labels=args.labels, notes=args.notes,
                price_item=args.price_item, simulation=bool(args.simulation), now=_as_of(args),
            )
            _print(args, result, salvage_scanner.format_assessment(result))
            return 0
        if action == "history":
            report = salvage_scanner.history(root)
            lines = [f"Salvage Scanner history: {report['count']} assessment(s)"]
            for row in report["assessments"]:
                lines.append(f"  - {row['id']}: {row['item']} ({row['condition']}) -> {row['pass_decision']} ({len(row['labels'])} label(s))")
            lines.append(report["note"])
            _print(args, report, lines)
            return 0
    except (Round15Error, ValueError, OSError) as exc:
        return _fail("Salvage Scanner", exc, args.json)
    return 2


def cmd_rig_watcher(args: Any) -> int:
    root = _workspace(args)
    try:
        action = args.action
        positional = list(args.args or [])
        if action == "configure":
            stage = args.stage or "observe"
            result = rig_watcher.configure(
                root, stage=stage, center_lat=args.center_lat, center_lon=args.center_lon,
                radius_m=args.radius_m, cameras=args.cameras, light_name=args.light_name,
                retention_days=args.retention_days, simulation=bool(args.simulation),
            )
            _print(args, result, [result["message"]] + rig_watcher.format_status(result["status"]))
            return 0
        if action == "status":
            report = rig_watcher.status(root, now=_as_of(args))
            _print(args, report, rig_watcher.format_status(report))
            return 0
        if action == "stage":
            stage = args.stage or (positional[0] if positional else "")
            if not stage:
                raise Round15Error("give a stage: observe, alerts_light, or light_track")
            result = rig_watcher.set_stage(root, stage, simulation=bool(args.simulation))
            _print(args, result, [result["message"]])
            return 0
        if action == "law-check":
            url = args.source_url or (positional[0] if positional else "")
            result = rig_watcher.law_check(root, url, args.checked_on, confirmed=bool(args.confirmed), now=_as_of(args))
            _print(args, result, [result["message"], result["law_check"]["reason"]])
            return 0
        if action == "consent":
            if args.enable and args.disable:
                raise Round15Error("choose either --enable or --disable, not both")
            if not args.enable and not args.disable:
                raise Round15Error("choose --enable --note \"...\" or --disable")
            result = rig_watcher.consent(root, enabled=bool(args.enable), note=args.note)
            _print(args, result, [result["message"], "Stage now: " + result["status"]["stage"]])
            return 0
        if action == "revoke":
            result = rig_watcher.consent(root, enabled=False, note=args.note or "Consent revoked by user")
            _print(args, result, [result["message"], "Stage now: " + result["status"]["stage"]])
            return 0
        if action == "event":
            camera = args.camera or (positional[0] if positional else "")
            kind = args.kind or (positional[1] if len(positional) > 1 else "")
            if not camera or not kind:
                raise Round15Error("give CAMERA and KIND: offgrid rig-watcher event cam-front person --lat 40.0 --lon -105.0 --simulation")
            at_value = args.at or args.as_of or None
            result = rig_watcher.record_event(
                root, camera, kind, at=at_value, lat=args.lat, lon=args.lon,
                simulation=bool(args.simulation), now=_as_of(args),
            )
            _print(args, result, rig_watcher.format_event(result))
            return 0
    except (Round15Error, ValueError, OSError) as exc:
        return _fail("Rig That Watches Itself", exc, args.json)
    return 2


HANDLERS = {
    "house-narrator": cmd_house_narrator,
    "phone-hub": cmd_phone_hub,
    "unboxing": cmd_unboxing,
    "pocket-apprentice": cmd_pocket_apprentice,
    "salvage-scanner": cmd_salvage_scanner,
    "rig-watcher": cmd_rig_watcher,
}
