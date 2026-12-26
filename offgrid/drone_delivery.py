"""Drone Delivery: pad-to-pad first, staged, with a legal check gate.

This tool plans only. It does not fly, arm, or control any aircraft, and it
does not request airspace authorization. Stage one is an empty pad-to-pad
flight within visual line of sight. Stage two, with a package, unlocks only
after a passed stage-one flight is recorded. No overflight of people, no
beyond-visual-line-of-sight flight, and no night flight without lights are
planned. Follow current FAA Part 107 or your local drone rules and airspace
rules. This is not legal advice or a flight clearance.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, List, Optional

from . import safety_cards, wow_common as common

FILENAME = "drone_delivery.json"
LAW_MAX_AGE_DAYS = 180
MAX_DISTANCE_M = 5000.0
MAX_PAYLOAD_KG = 5.0
INVALID_ROUTE_MESSAGE = "the saved drone delivery route is incomplete or invalid. Run configure again. Saved data was not changed."
INVALID_LAW_CHECK_REASON = "Saved drone delivery rules check is incomplete or invalid. Run law-check again. Saved data was not changed."


DroneDeliveryError = common.WowError


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(
        workspace,
        FILENAME,
        lambda: {"site": None, "law_check": None, "flights": [], "plans": []},
    )


def configure(
    workspace: Any,
    home_pad: str,
    dest_pad: str,
    *,
    distance_m: Any,
    aircraft: str,
    max_payload_kg: Any = 2.0,
    max_wind_mph: Any = 20.0,
    vlos: bool = True,
    over_people: bool = False,
    controlled_airspace: bool = False,
    airspace_authorized: bool = False,
    night: bool = False,
    anti_collision_lights: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    home = common.clean_text(home_pad, 80, "home pad", required=True)
    dest = common.clean_text(dest_pad, 80, "destination pad", required=True)
    if home.lower() == dest.lower():
        raise DroneDeliveryError("home pad and destination pad must be different places")
    clean_aircraft = common.clean_text(aircraft, 80, "aircraft", required=True)
    distance = common.as_number(distance_m, "distance in metres", low=10.0, high=MAX_DISTANCE_M)
    payload = common.as_number(max_payload_kg, "maximum payload kg", low=0.1, high=MAX_PAYLOAD_KG)
    wind = common.as_number(max_wind_mph, "maximum wind mph", low=1.0, high=40.0)
    state = _state(workspace)
    site = {
        "home_pad": home,
        "dest_pad": dest,
        "distance_m": round(distance, 1),
        "aircraft": clean_aircraft,
        "max_payload_kg": round(payload, 2),
        "max_wind_mph": round(wind, 1),
        "vlos": bool(vlos),
        "over_people": bool(over_people),
        "controlled_airspace": bool(controlled_airspace),
        "airspace_authorized": bool(airspace_authorized),
        "night": bool(night),
        "anti_collision_lights": bool(anti_collision_lights),
        "configured_at": common.now_iso(now),
    }
    state["site"] = site
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved pad-to-pad route: {home} to {dest}, {site['distance_m']} m, aircraft {clean_aircraft}. Stage one is an empty visual-line-of-sight pad-to-pad flight.",
        "site": site,
        "notes": [
            "OffGrid plans only. It does not fly, arm, or control the aircraft and does not request airspace authorization.",
            "Stage two with a package unlocks only after a passed stage-one empty flight is recorded.",
            "Overflight of people and beyond-visual-line-of-sight flight are refused in this first build.",
        ],
        "safety": [safety_cards.get_card("drone_delivery")],
    }


def law_check(
    workspace: Any,
    source_url: str,
    checked_on: Any,
    *,
    confirmed: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    if not confirmed:
        raise DroneDeliveryError(
            "confirm that you checked current local drone, airspace, and privacy rules with --confirmed"
        )
    url = common.validate_https_url(source_url)
    today = common.today(now)
    day = common.parse_date(checked_on, "checked on")
    if day > today:
        raise DroneDeliveryError("checked on date cannot be in the future")
    state = _state(workspace)
    existing_check = state.get("law_check")
    law_number = 1
    if isinstance(existing_check, dict):
        raw_id = str(existing_check.get("id") or "law-0")
        try:
            law_number = int(raw_id.split("-")[-1]) + 1
        except (TypeError, ValueError):
            law_number = 1
    check = {
        "id": f"law-{law_number}",
        "source_url": url,
        "checked_on": day.isoformat(),
        "confirmed": True,
        "recorded_at": common.now_iso(now),
    }
    state["law_check"] = check
    common.save_state(workspace, FILENAME, state)
    report = law_status(workspace, now=now)
    return {
        "message": f"Saved drone rules check from {url} dated {day.isoformat()}. Current: {'yes' if report['current'] else 'no'}.",
        "law_check": check,
        "current": report["current"],
        "reason": report["reason"],
        "note": "OffGrid does not check rules for you and does not fetch the page. Check the FAA and local rules yourself; this is not legal advice.",
        "safety": [safety_cards.get_card("drone_delivery")],
    }


def _saved_law_check(state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    check = state.get("law_check")
    if not isinstance(check, dict):
        return None
    checked_on = check.get("checked_on")
    if not isinstance(checked_on, str):
        return None
    try:
        common.parse_date(checked_on, "checked on")
    except common.WowError:
        return None
    return check


def law_status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    raw_check = state.get("law_check")
    check = _saved_law_check(state)
    today = common.today(now)
    if not raw_check:
        return {"current": False, "reason": "No drone rules check is saved yet. Run: offgrid drone-delivery law-check --source-url https://... --checked-on YYYY-MM-DD --confirmed", "check": None}
    if check is None:
        return {"current": False, "reason": INVALID_LAW_CHECK_REASON, "check": None}
    checked = common.parse_date(check["checked_on"], "checked on")
    age = (today - checked).days
    current = 0 <= age <= LAW_MAX_AGE_DAYS
    reason = (
        f"Rules check is current ({age} days old, limit {LAW_MAX_AGE_DAYS} days)."
        if current
        else f"Rules check is stale ({age} days old, limit {LAW_MAX_AGE_DAYS} days). Check current rules again."
    )
    return {"current": current, "reason": reason, "check": check, "age_days": age, "max_age_days": LAW_MAX_AGE_DAYS}


def _saved_site(state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    site = state.get("site")
    if not isinstance(site, dict):
        return None
    for key in ("home_pad", "dest_pad", "aircraft"):
        if not isinstance(site.get(key), str) or not site[key].strip():
            return None
    for key in ("distance_m", "max_payload_kg", "max_wind_mph"):
        value = site.get(key)
        if isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(number):
            return None
    for key in (
        "vlos",
        "over_people",
        "controlled_airspace",
        "airspace_authorized",
        "night",
        "anti_collision_lights",
    ):
        if not isinstance(site.get(key), bool):
            return None
    return site


def _stage_one_passed(state: Dict[str, Any]) -> bool:
    flights = state.get("flights")
    if not isinstance(flights, list):
        return False
    stage_one: List[Dict[str, Any]] = []
    for row in flights:
        if not isinstance(row, dict):
            continue
        try:
            stage_number = int(row.get("stage", 0))
        except (TypeError, ValueError):
            continue
        if stage_number == 1:
            stage_one.append(row)
    return bool(stage_one and stage_one[-1].get("passed"))


def plan(
    workspace: Any,
    *,
    payload_kg: Any = 0.0,
    wind_mph: Any = 0.0,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    site = _saved_site(state)
    if site is None:
        if state.get("site"):
            raise DroneDeliveryError(INVALID_ROUTE_MESSAGE)
        raise DroneDeliveryError("configure the pads first: offgrid drone-delivery configure --home-pad \"Cabin\" --dest-pad \"Dock\" --distance-m 800 --aircraft \"MODEL\"")
    payload = common.as_number(payload_kg, "payload kg", low=0.0, high=MAX_PAYLOAD_KG)
    wind = common.as_number(wind_mph, "wind mph", low=0.0, high=100.0)
    law = law_status(workspace, now=now)
    blockers: List[str] = []
    if not law["current"]:
        blockers.append("legal: " + law["reason"])
    if not site.get("vlos"):
        blockers.append("beyond visual line of sight is not supported in this staged build; fly only within visual line of sight.")
    if site.get("over_people"):
        blockers.append("flight over people is refused; move the route or use a qualified waiver process outside OffGrid.")
    if site.get("controlled_airspace") and not site.get("airspace_authorized"):
        blockers.append("controlled airspace needs current FAA authorization; OffGrid does not request it. Confirm authorization outside OffGrid first.")
    if site.get("night") and not site.get("anti_collision_lights"):
        blockers.append("night flight needs anti-collision lights on the aircraft.")
    if payload > float(site["max_payload_kg"]):
        blockers.append(f"payload {payload:g} kg is above the configured {site['max_payload_kg']} kg limit.")
    if wind > float(site["max_wind_mph"]):
        blockers.append(f"wind {wind:g} mph is above the configured {site['max_wind_mph']} mph limit.")
    stage_one_ok = _stage_one_passed(state)
    if payload > 0.0 and not stage_one_ok:
        blockers.append("stage one is needed first: record a passed empty pad-to-pad flight before a package flight.")

    if blockers:
        verdict = "BLOCKED"
    elif payload > 0.0:
        verdict = "READY_STAGE_TWO_PACKAGE_PAD_TO_PAD"
    else:
        verdict = "READY_STAGE_ONE_EMPTY_PAD_TO_PAD"

    stages: List[Dict[str, Any]] = []
    if not blockers or (payload == 0.0 and verdict == "BLOCKED"):
        stages.append(
            {
                "stage": 1,
                "name": "empty pad-to-pad verification flight",
                "payload_kg": 0.0,
                "ready": not blockers,
                "checks": [
                    "Inspect props, arms, battery latch, and payload latch before power on.",
                    "Confirm home pad and destination pad are clear of people, animals, and loose objects.",
                    "Confirm battery charge for the round trip with reserve. Set a conservative low-battery return point.",
                    "Take off to a low hover, check control response, then fly pad-to-pad within visual line of sight.",
                    "Land on the destination pad, stop props, then return the same way. Record the real result with record-flight 1 --passed or --failed.",
                ],
            }
        )
    if stage_one_ok:
        stages.append(
            {
                "stage": 2,
                "name": "package pad-to-pad flight",
                "payload_kg": round(payload, 2),
                "ready": not blockers,
                "checks": [
                    "Attach the package securely and confirm it is inside the aircraft payload limit.",
                    "Confirm the package is balanced, cannot swing into props, and the release or lowering method is tested on the ground.",
                    "Repeat the pad checks and fly the same pad-to-pad route within visual line of sight.",
                    "Keep people away from both pads. Never fly over people. Record the real result with record-flight 2.",
                ],
            }
        )

    plans = state.setdefault("plans", [])
    record = {
        "id": f"plan-{len(plans) + 1}",
        "at": common.now_iso(now),
        "verdict": verdict,
        "payload_kg": round(payload, 2),
        "wind_mph": round(wind, 1),
        "blockers": blockers,
        "stages": stages,
        "stage_one_passed": stage_one_ok,
    }
    plans.append(
        {
            "id": record["id"],
            "at": record["at"],
            "verdict": verdict,
            "payload_kg": record["payload_kg"],
            "blocker_count": len(blockers),
        }
    )
    common.save_state(workspace, FILENAME, state)
    if blockers:
        message = f"Drone delivery plan blocked: {blockers[0]}"
    else:
        message = f"Drone delivery plan {verdict}: pad-to-pad only, within visual line of sight."
    return {
        "message": message,
        "site": site,
        "plan": record,
        "law": law,
        "legal_note": "OffGrid does not fly the aircraft, request airspace authorization, or replace FAA Part 107 or local rules. Confirm current rules and airspace before any flight.",
        "note": "Planning only. No aircraft is armed, flown, or controlled. No pad-to-pad flight over people, no beyond-visual-line-of-sight flight, and stage two waits for a passed stage-one flight.",
        "safety": [safety_cards.get_card("drone_delivery")],
    }


def record_flight(
    workspace: Any,
    stage: Any,
    *,
    passed: bool,
    note: str = "",
    at: Any = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    if _saved_site(state) is None:
        if state.get("site"):
            raise DroneDeliveryError(INVALID_ROUTE_MESSAGE)
        raise DroneDeliveryError("configure the pads first before recording a flight.")
    try:
        stage_number = int(stage)
    except (TypeError, ValueError):
        raise DroneDeliveryError("stage must be 1 or 2") from None
    if stage_number not in (1, 2):
        raise DroneDeliveryError("stage must be 1 or 2")
    if stage_number == 2 and not _stage_one_passed(state):
        raise DroneDeliveryError("record a passed stage-one empty pad-to-pad flight before a stage-two package flight.")
    today = common.today(now)
    day = common.parse_date(at, "flight date") if at not in (None, "") else today
    if day > today:
        raise DroneDeliveryError("flight date cannot be in the future")
    clean_note = common.clean_text(note, 500, "note")
    flights = state.setdefault("flights", [])
    flight = {
        "id": f"flight-{len(flights) + 1}",
        "stage": stage_number,
        "passed": bool(passed),
        "at": day.isoformat(),
        "note": clean_note,
        "recorded_at": common.now_iso(now),
    }
    flights.append(flight)
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Recorded real stage-{stage_number} flight as {'passed' if passed else 'failed'}.",
        "flight": flight,
        "stage_one_passed": _stage_one_passed(state),
        "note": "Only record a flight that really happened. OffGrid does not fly or verify the flight.",
        "safety": [safety_cards.get_card("drone_delivery")],
    }


def status(workspace: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    state = _state(workspace)
    raw_site = state.get("site")
    site = _saved_site(state)
    law = law_status(workspace, now=now)
    flights = state.get("flights")
    flights = flights if isinstance(flights, list) else []
    plans = state.get("plans")
    plans = plans if isinstance(plans, list) else []
    stage_one_ok = _stage_one_passed(state)
    plan_count = len(plans)
    if site is not None:
        message = (
            f"Drone delivery route saved: {site['home_pad']} to {site['dest_pad']} ({site['distance_m']} m). "
            f"Rules check {'is current' if law['current'] else 'is not current'}; "
            f"stage one {'passed' if stage_one_ok else 'not passed'}; "
            f"{len(flights)} flight(s) and {plan_count} plan(s) saved."
        )
    elif raw_site:
        message = INVALID_ROUTE_MESSAGE[0].upper() + INVALID_ROUTE_MESSAGE[1:]
    else:
        message = "No drone delivery route is configured yet. Run: offgrid drone-delivery configure --home-pad \"Cabin\" --dest-pad \"Dock\" --distance-m 800 --aircraft \"MODEL\""
    return {
        "configured": site is not None,
        "site": site,
        "law": law,
        "stage_one_passed": stage_one_ok,
        "flight_count": len(flights),
        "plan_count": plan_count,
        "message": message,
        "note": "Planning only; no flight control, no airspace authorization, no legal advice. Follow current FAA Part 107 or local rules.",
        "safety": [safety_cards.get_card("drone_delivery")],
    }


def format_plan(result: Dict[str, Any]) -> List[str]:
    plan_record = result["plan"]
    lines = [
        result["message"],
        f"Verdict: {plan_record['verdict']}",
        f"Route: {result['site']['home_pad']} to {result['site']['dest_pad']} ({result['site']['distance_m']} m); payload {plan_record['payload_kg']} kg; wind {plan_record['wind_mph']} mph",
    ]
    if plan_record["blockers"]:
        lines.append("Blockers:")
        for blocker in plan_record["blockers"]:
            lines.append("  - " + blocker)
    for stage in plan_record["stages"]:
        lines.append(f"Stage {stage['stage']}: {stage['name']} - {'READY' if stage['ready'] else 'BLOCKED'}")
        for check in stage["checks"]:
            lines.append("  - " + check)
    lines.append(result["legal_note"])
    lines.append(result["note"])
    for card in result.get("safety") or []:
        lines.extend(safety_cards.format_card(card))
    return lines
