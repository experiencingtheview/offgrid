"""Vehicle Escape & Recovery Coach: safe winch and jacking guidance.

The coach gives plain steps for a stuck or damaged vehicle. It refuses to
plan work under a vehicle held only by a jack, and it never tells you to use
a tow ball, tie-down, or an unrated point for recovery. Winching needs rated
points and gear, a dampener on the line, and people kept out of the line.
Moving or rising water is an emergency: get out and to high ground, do not
enter it. OffGrid controls no vehicle and gives no recovery rating for your
gear. Follow the vehicle manual and ask a qualified person when unsure.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from . import round12_common as common, safety_cards

FILENAME = "vehicle_escape_coach.json"
SITUATIONS = ("stuck", "high_center", "flat_tire", "water", "buried")
SURFACES = ("sand", "mud", "snow", "rock", "gravel", "road", "water")
VEHICLES = ("car", "van", "rv", "truck", "other")


class EscapeCoachError(common.Round12Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"plans": [], "next_plan": 1})


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("vehicle_recovery")


def plan(
    workspace: Any,
    situation: str,
    *,
    vehicle: str = "car",
    surface: str = "",
    alone: bool = False,
    winch: bool = False,
    safety_ack: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    if not safety_ack:
        raise EscapeCoachError("confirm the safety gate first (--safety-ack): rated recovery points and gear only, keep people out of the line, never go under a vehicle held only by a jack, and never enter moving or rising water.")
    situation_key = str(situation or "").strip().lower().replace("-", "_").replace(" ", "_")
    if situation_key not in SITUATIONS:
        raise EscapeCoachError(f"situation must be one of: {', '.join(SITUATIONS)}")
    raw_surface = str(surface or "").strip().lower()
    if raw_surface and raw_surface not in SURFACES:
        raise EscapeCoachError(f"surface must be one of: {', '.join(SURFACES)}")
    if situation_key == "water":
        surface_key = "water"
    elif situation_key == "flat_tire":
        surface_key = raw_surface if raw_surface and raw_surface != "water" else "road"
    else:
        surface_key = raw_surface or "sand"
    use_winch = bool(winch) and situation_key in ("stuck", "buried", "high_center")
    vehicle_key = str(vehicle or "car").strip().lower()
    if vehicle_key not in VEHICLES:
        raise EscapeCoachError(f"vehicle must be one of: {', '.join(VEHICLES)}")
    steps: List[str] = []
    warnings: List[str] = []
    do_not: List[str] = []
    if situation_key == "water":
        verdict = "EMERGENCY_GET_OUT"
        steps = [
            "If water is moving, rising, or above the wheel hubs, do not drive into it or stay in the vehicle. Unbuckle, get out, and move to higher ground on foot only if it is safe.",
            "If you cannot get out safely, call your local emergency number and follow their instructions. Get on the roof only if water is rising inside the vehicle.",
            "Do not walk or drive through moving water. Do not try to winch from moving or rising water.",
        ]
        do_not = ["Never enter moving water to attach a strap, winch, or jack.", "Never drive into a flooded road."]
    elif situation_key == "flat_tire":
        verdict = "JACK_AND_STANDS_ONLY"
        steps = [
            "Stop on firm, level ground well away from traffic. Turn on hazard lights, set the parking brake, put the vehicle in park or low gear, and chock the wheel opposite the one you change.",
            "Loosen the lug nuts slightly while the wheel is still on the ground, as the manual says. Never put any part of your body in the traffic lane.",
            "Use the vehicle's jack only to lift the vehicle. Before any part of a person goes under the vehicle, lower it onto rated jack stands on firm, level ground. Never work under a vehicle held only by a jack.",
            "If you are alone, on a slope, in traffic, or the ground is soft or uneven, do not get under the vehicle. Call a roadside service or ask for help.",
            "Fit the spare, hand-tighten the nuts in a star pattern, lower the vehicle, then torque the nuts to the manual's value and recheck after a short drive.",
        ]
        warnings.append("Use rated stands on hard, level ground. A jack is for lifting only, never for support.")
        do_not = ["Never go under a vehicle supported only by a jack, tire, block of wood, or loose bricks.", "Never let anyone stay inside a vehicle while it is jacked up."]
    else:
        steps = [
            "Stop spinning the tires. Spinning digs the vehicle deeper and can overheat or throw parts.",
            "Check for danger: traffic, rising water, exhaust fumes in your space, fire, or a slope. If the vehicle is in danger or on a steep slope, get everyone to safety and call for help.",
            "Use traction aids you have (mats, boards, gravel) and dig clear space around the wheels if the ground is soft. Clear snow or mud from the underside only from outside the vehicle.",
            "Check the owner's manual for recovery points and towing limits. Only use recovery points the manufacturer rated for recovery. Never use a tow ball, tie-down, bumper bracket, or axle unless the manual says it is rated.",
            "Use only rated recovery straps, shackles, and winch lines. Evaluate the load: a vehicle stuck in mud or sand can need two to three times its normal weight in pulling force.",
            "Clear all people from the area, agree on signals, and keep everyone out of the line of a strap, rope, or winch cable. Use a dampener on the line.",
        ]
        verdict = "SAFE_RECOVERY_PLAN"
        if use_winch:
            verdict = "WINCH_PLAN_SAFETY_GATE"
            steps.extend(
                [
                    "Use a winch line and rated hardware in good condition. Never use a stretch recovery strap as a winch line. Put a winch dampener on the line.",
                    "Wear gloves and keep hands and fingers away from the fairlead and drum. Never let anyone stand in line with the cable or anchor.",
                    "Anchor to a rated point or vehicle recovery point. Use rated tree straps and shackles; never wrap a winch line around a tree, bumper, or tow ball.",
                    "Keep the line tight and pull smoothly. Stop for fraying, heat, slipping, or any person in the line.",
                ]
            )
        if situation_key in ("buried", "high_center"):
            warnings.append("If the frame is on the ground or the vehicle is high-centered, lifting or digging by hand can be dangerous. Ask a recovery service or qualified helper.")
        if surface_key in ("mud", "sand"):
            warnings.append("Mud and sand can multiply the pull force needed. Use rated gear with a large safety margin and never stand near the line.")
        if alone:
            warnings.append("You are alone. Recovery is much more dangerous without a helper or spotter. Consider calling a recovery service or waiting for help.")
        do_not = [
            "Never use a tow ball, tie-down point, or unrated bracket as a recovery point.",
            "Never stand in line with a strap, rope, cable, or anchor while it is under tension.",
            "Never use a winch to lift a vehicle or hold it for work underneath.",
            "Never join recovery straps with a steel shackle or use damaged straps, cables, or hooks.",
        ]
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    state = _state(workspace)
    plan_id = f"recovery-{int(state.get('next_plan', 1))}"
    state["next_plan"] = int(state.get("next_plan", 1)) + 1
    row = {
        "id": plan_id,
        "situation": situation_key,
        "vehicle": vehicle_key,
        "surface": surface_key,
        "alone": bool(alone),
        "winch": use_winch,
        "verdict": verdict,
        "steps": steps,
        "do_not": do_not,
        "warnings": warnings,
        "hardware_controlled": False,
        "created_at": common.now_iso(current),
    }
    state.setdefault("plans", []).append(row)
    state["plans"] = state["plans"][-100:]
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"{plan_id} saved for {situation_key} ({vehicle_key}, {surface_key}): {verdict}.",
        "plan": row,
        "steps": steps,
        "do_not": do_not,
        "warnings": warnings,
        "safety": _card(),
        "note": "Planning steps only. OffGrid controls no vehicle and does not rate your gear. Follow the vehicle manual and ask a qualified person when unsure.",
    }


def history(workspace: Any) -> List[Dict[str, Any]]:
    return list(_state(workspace).get("plans") or [])


def status(workspace: Any) -> Dict[str, Any]:
    rows = history(workspace)
    latest = rows[-1] if rows else None
    return {
        "configured": bool(rows),
        "count": len(rows),
        "latest": latest,
        "message": (f"Latest recovery plan: {latest['id']} - {latest['verdict']}" if latest else "No recovery plan yet. Run: offgrid vehicle-escape plan stuck --surface sand --safety-ack"),
        "note": "Local planning only. No vehicle control. Follow the vehicle manual.",
        "safety": _card(),
    }


def format_plan(result: Mapping[str, Any]) -> List[str]:
    row = result["plan"]
    lines = [
        "Vehicle Escape & Recovery Coach",
        f"Plan: {row['id']}  |  Situation: {row['situation']}  |  Vehicle: {row['vehicle']}  |  Surface: {row['surface']}  |  Verdict: {row['verdict']}",
        f"Alone: {'yes' if row['alone'] else 'no'}  |  Winch: {'yes' if row['winch'] else 'no'}",
        "Steps:",
    ]
    lines.extend("  - " + step for step in result.get("steps") or row.get("steps") or [])
    if result.get("do_not") or row.get("do_not"):
        lines.append("Never:")
        lines.extend("  - " + item for item in (result.get("do_not") or row.get("do_not") or []))
    for warning in result.get("warnings") or row.get("warnings") or []:
        lines.append("Warning: " + warning)
    lines.append("Hardware controlled: no. " + str(result.get("note") or ""))
    for line in safety_cards.format_card(result.get("safety") or _card()):
        lines.append(line)
    return lines
