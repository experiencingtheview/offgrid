"""Rig Spotter: guidance-first spotting steps for backing and tight moves.

This tool gives a spoken-style plan for a helper on the ground. It is guidance
only. It controls no steering, brake, throttle, or transmission, and it makes
no autonomous driving claim. It uses no cameras, radar, or sensors. If no
spotter is available, it says to get out and look or wait for help. The driver
stays responsible and must stop on STOP or when the spotter is not visible.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from . import safety_cards, wow_common as common

FILENAME = "rig_spotter.json"
VEHICLES = ("rv", "van", "truck", "car", "trailer")
MANEUVERS = ("straight_back", "left_turn", "right_turn", "parking", "departure")
MIN_OVERHEAD_MARGIN_FT = 1.0


RigSpotterError = common.WowError


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"rig": None, "plans": []})


def configure(
    workspace: Any,
    *,
    vehicle: str = "rv",
    height_ft: Any = 11.0,
    width_ft: Any = 8.5,
    length_ft: Any = 30.0,
    trailer_ft: Any = 0.0,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    clean_vehicle = str(vehicle or "rv").strip().lower()
    if clean_vehicle not in VEHICLES:
        raise RigSpotterError(f"vehicle must be one of: {', '.join(VEHICLES)}")
    height = common.as_number(height_ft, "height feet", low=3.0, high=15.0)
    width = common.as_number(width_ft, "width feet", low=4.0, high=10.0)
    length = common.as_number(length_ft, "length feet", low=8.0, high=70.0)
    trailer = common.as_number(trailer_ft, "trailer feet", low=0.0, high=40.0)
    state = _state(workspace)
    rig = {
        "vehicle": clean_vehicle,
        "height_ft": round(height, 1),
        "width_ft": round(width, 1),
        "length_ft": round(length, 1),
        "trailer_ft": round(trailer, 1),
        "configured_at": common.now_iso(now),
    }
    state["rig"] = rig
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Saved rig size: {clean_vehicle}, {rig['length_ft']} ft long"
        + (f" plus {rig['trailer_ft']} ft trailer" if rig["trailer_ft"] else "")
        + f", {rig['width_ft']} ft wide, {rig['height_ft']} ft tall.",
        "rig": rig,
        "note": "Measure your own rig and check the height sign at every low clearance. OffGrid uses no cameras, radar, or sensors and does not drive the vehicle.",
        "safety": [safety_cards.get_card("rig_spotter")],
    }


def _base_steps() -> List[str]:
    return [
        "Agree on signals before the driver moves: open hand or shout STOP means stop now; arm out and push down means back slowly.",
        "The spotter stands where the driver can see them in a mirror or out the window and stays out of the path of travel.",
        "Never stand directly behind or in front of the vehicle, and never walk backward into another vehicle or object.",
        "If the driver loses sight of the spotter, or hears STOP, the driver stops at once.",
        "Use GO, SLOW, and STOP words only. Call out hazards and distances in feet.",
        "This is guidance only. The driver stays responsible and the vehicle is controlled by the driver, not by OffGrid.",
    ]


def _maneuver_steps(maneuver: str, rig: Dict[str, Any]) -> List[str]:
    if maneuver == "straight_back":
        return [
            f"Walk around the full rig first; the rig is {rig['length_ft']} ft long" + (f" plus a {rig['trailer_ft']} ft trailer." if rig["trailer_ft"] else "."),
            "Stand at the rear corner on the driver's mirror side, about 6 to 8 ft off the side, and stay visible.",
            "Signal GO only when the full path is clear; call SLOW near people, posts, or the end point.",
            "Call the distance to the stop point in feet, then call STOP early enough to stop short.",
        ]
    if maneuver in ("left_turn", "right_turn"):
        side = "right" if maneuver == "right_turn" else "left"
        return [
            f"Walk the {side} side and the front swing area. A long rig swings wide and the rear tail swings the other way.",
            f"Stand where the driver can see you on the {side} side, clear of the curb, wall, and path of travel.",
            "Watch the tail swing and the overhead clearance. Call STOP at once if any part is close to an object or wire.",
            "Guide the driver one move at a time: GO, SLOW, STOP. Recheck the corners before the next move.",
        ]
    if maneuver == "parking":
        return [
            "Walk the spot first. Check width, overhead branches or wires, posts, and the exit path.",
            "Stand at the side corner where the driver can see you and stay clear of the turn path.",
            "Call the distance to the stop point or wheel stop, then call STOP. Do not wave the driver into an unseen object.",
            "After stopping, set the parking brake, shift to park, and use wheel chocks on a slope before anyone leaves the cab.",
        ]
    return [
        f"Walk around the rig and check overhead clearance against the {rig['height_ft']} ft height before moving.",
        "The spotter stays at the side where the driver can see them and watches the roof line, awning, and tail.",
        "Call STOP at once for wires, low branches, or a low canopy. Never guide a rig under a clearance lower than its height plus one foot.",
        "Guide the driver out one move at a time with GO, SLOW, and STOP.",
    ]


def plan(
    workspace: Any,
    maneuver: str,
    *,
    spotter: bool = True,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    state = _state(workspace)
    rig = state.get("rig")
    if not rig:
        raise RigSpotterError("configure the rig size first: offgrid rig-spotter configure --vehicle rv --height-ft 11 --width-ft 8.5 --length-ft 30")
    clean_maneuver = str(maneuver or "").strip().lower()
    if clean_maneuver not in MANEUVERS:
        raise RigSpotterError(f"maneuver must be one of: {', '.join(MANEUVERS)}")
    if spotter:
        verdict = "SPOTTER_GUIDED"
        steps = _base_steps() + _maneuver_steps(clean_maneuver, rig)
        message = f"Spotter guidance plan for {clean_maneuver}. The spotter is outside the vehicle and the driver keeps control."
    else:
        verdict = "GET_OUT_AND_LOOK_OR_WAIT_FOR_SPOTTER"
        steps = [
            "No spotter is available. Do not back up relying on a camera or sensor alone.",
            "Stop in a safe place, set the parking brake, shift to park, and get out and look.",
            "If you cannot see the full path from the driver seat, ask someone to spot for you or move to a place where you can see.",
        ]
        message = "No spotter available: get out and look or wait for a spotter. OffGrid gives no self-spotting or autonomous backing steps."
    plans = state.setdefault("plans", [])
    record = {
        "id": f"plan-{len(plans) + 1}",
        "at": common.now_iso(now),
        "maneuver": clean_maneuver,
        "verdict": verdict,
        "spotter_present": bool(spotter),
        "steps": steps,
        "guidance_only": True,
        "autonomous_driving": False,
        "controls_vehicle": False,
        "cameras_or_sensors_used": False,
    }
    plans.append(
        {"id": record["id"], "at": record["at"], "maneuver": clean_maneuver, "verdict": verdict}
    )
    common.save_state(workspace, FILENAME, state)
    return {
        "message": message,
        "plan": record,
        "rig": rig,
        "note": "Guidance only. OffGrid does not steer, brake, or drive, and makes no autonomous driving claim. The driver stays responsible and must stop on STOP or when the spotter is not visible.",
        "safety": [safety_cards.get_card("rig_spotter")],
    }


def clearance(workspace: Any, overhead_ft: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rig = state.get("rig")
    if not rig:
        raise RigSpotterError("configure the rig size first: offgrid rig-spotter configure --vehicle rv --height-ft 11 --width-ft 8.5 --length-ft 30")
    overhead = common.as_number(overhead_ft, "overhead clearance feet", low=0.0, high=100.0)
    margin = round(overhead - float(rig["height_ft"]), 2)
    if margin >= MIN_OVERHEAD_MARGIN_FT:
        verdict = "GO"
        message = f"Clearance {overhead:g} ft leaves {margin:g} ft over the {rig['height_ft']} ft rig. GO slowly, watching the roof line."
    elif margin >= 0:
        verdict = "STOP_LOW_MARGIN"
        message = f"Clearance {overhead:g} ft leaves only {margin:g} ft over the {rig['height_ft']} ft rig. STOP: the margin is under {MIN_OVERHEAD_MARGIN_FT:g} ft. Use another route."
    else:
        verdict = "STOP_WILL_HIT"
        message = f"Clearance {overhead:g} ft is lower than the {rig['height_ft']} ft rig by {abs(margin):g} ft. STOP: do not enter."
    return {
        "verdict": verdict,
        "message": f"{verdict}: {message}",
        "overhead_ft": round(overhead, 2),
        "rig_height_ft": rig["height_ft"],
        "margin_ft": margin,
        "required_margin_ft": MIN_OVERHEAD_MARGIN_FT,
        "guidance_only": True,
        "controls_vehicle": False,
        "note": "Measured from the numbers you entered. Check the posted clearance sign and any low wires yourself.",
        "safety": [safety_cards.get_card("rig_spotter")],
    }


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rig = state.get("rig")
    plans = state.get("plans") or []
    return {
        "configured": bool(rig),
        "rig": rig,
        "plan_count": len(plans),
        "last_plan": plans[-1] if plans else None,
        "message": "No rig is configured yet. Run: offgrid rig-spotter configure --vehicle rv --height-ft 11 --width-ft 8.5 --length-ft 30"
        if not rig
        else f"Rig saved: {rig['vehicle']}, {rig['length_ft']} ft long, {rig['width_ft']} ft wide, {rig['height_ft']} ft tall. Plans saved: {len(plans)}.",
        "note": "Guidance only. OffGrid controls no vehicle and makes no autonomous driving claim.",
        "safety": [safety_cards.get_card("rig_spotter")],
    }


def history(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    rows = list(state.get("plans") or [])
    return {"count": len(rows), "plans": rows, "note": "Guidance plans are guidance only and control no vehicle."}


def format_plan(result: Dict[str, Any]) -> List[str]:
    plan_record = result["plan"]
    lines = [
        result["message"],
        f"Verdict: {plan_record['verdict']}",
        "Spotter steps:" if plan_record.get("spotter_present", True) else "Steps:",
    ]
    for step in plan_record["steps"]:
        lines.append("  - " + step)
    lines.append("Autonomous driving: no. Controls vehicle: no. Cameras or sensors used: no.")
    lines.append(result["note"])
    for card in result.get("safety") or []:
        lines.extend(safety_cards.format_card(card))
    return lines
