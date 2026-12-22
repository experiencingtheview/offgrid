"""Workshop Dust & Fume Guard: local ventilation and PPE risk screen.

You pick the activity, ventilation, and PPE you will use. The tool gives a
plain stop or fix-first verdict. It never says a dusty or fume-filled shop is
safe and never replaces a qualified ventilation or occupational-safety check.
Ventilation at the source comes first; a respirator is the last layer, and a
dust mask is not a fume or solvent mask. Never mix cleaners and never weld in
a closed tank or confined space without trained help.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from . import round12_common as common, safety_cards

FILENAME = "workshop_air_guard.json"
VENTILATION = ("none", "open_door", "fan_window", "local_exhaust", "outdoor")
PPE = ("none", "dust_mask", "n95", "respirator")
ACTIVITIES: Dict[str, Dict[str, Any]] = {
    "sanding_wood": {"label": "Sanding wood", "hazard": "wood dust", "fume": False, "source_exhaust": True, "respirator": "n95", "enclosed_stop": False},
    "cutting_wood": {"label": "Cutting or sawing wood", "hazard": "wood dust", "fume": False, "source_exhaust": True, "respirator": "n95", "enclosed_stop": False},
    "grinding_metal": {"label": "Grinding metal", "hazard": "metal dust and sparks", "fume": False, "source_exhaust": True, "respirator": "n95", "enclosed_stop": False},
    "welding": {"label": "Welding", "hazard": "welding fume and gases", "fume": True, "source_exhaust": True, "respirator": "respirator", "enclosed_stop": True},
    "painting_solvent": {"label": "Painting with solvent paint", "hazard": "solvent vapor", "fume": True, "source_exhaust": True, "respirator": "respirator", "enclosed_stop": True},
    "spray_paint": {"label": "Spray painting", "hazard": "fine paint mist and solvent vapor", "fume": True, "source_exhaust": True, "respirator": "respirator", "enclosed_stop": True},
    "gluing_epoxy": {"label": "Gluing with epoxy or strong adhesive", "hazard": "epoxy and solvent vapor", "fume": True, "source_exhaust": True, "respirator": "respirator", "enclosed_stop": True},
    "mixing_cleaners": {"label": "Mixing cleaners", "hazard": "toxic gas", "fume": True, "source_exhaust": False, "respirator": "respirator", "enclosed_stop": True},
}
VERDICTS = (
    "REFUSED_DO_NOT_MIX",
    "STOP_DO_NOT_START",
    "NEEDS_LOCAL_EXHAUST",
    "IMPROVE_VENTILATION",
    "USE_CORRECT_RESPIRATOR",
    "CONTROL_IN_PLACE_CHECK_AGAIN",
)


class WorkshopAirError(common.Round12Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"assessments": [], "next_assessment": 1})


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("workshop_air")


def assess(
    workspace: Any,
    activity: str,
    *,
    ventilation: str = "none",
    ppe: str = "none",
    enclosed: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    key = str(activity or "").strip().lower().replace("-", "_").replace(" ", "_")
    if key not in ACTIVITIES:
        raise WorkshopAirError(f"activity must be one of: {', '.join(ACTIVITIES)}")
    vent = str(ventilation or "none").strip().lower().replace("-", "_").replace(" ", "_")
    if vent not in VENTILATION:
        raise WorkshopAirError(f"ventilation must be one of: {', '.join(VENTILATION)}")
    protection = str(ppe or "none").strip().lower().replace("-", "_").replace(" ", "_")
    if protection not in PPE:
        raise WorkshopAirError(f"PPE must be one of: {', '.join(PPE)}")
    info = ACTIVITIES[key]
    reasons: List[str] = []
    warnings: List[str] = []
    steps: List[str] = []
    if key == "mixing_cleaners":
        verdict = "REFUSED_DO_NOT_MIX"
        reasons.append("Mixing cleaners such as bleach and ammonia can make toxic gas")
        steps = [
            "Do not mix cleaners. Use one product at a time as the label says.",
            "Open a window or door and leave the area if you smell a strong chemical odor or feel dizzy.",
            "If someone has trouble breathing or is overcome by fumes, get them to fresh air and call your local emergency number.",
        ]
    elif enclosed and (info["enclosed_stop"] or vent == "none"):
        verdict = "STOP_DO_NOT_START"
        reasons.append("This activity makes fumes or fine dust in an enclosed or unvented space")
        if info["fume"]:
            reasons.append("Welding, solvent, spray, and epoxy fumes can build up fast and can ignite")
        steps = [
            "Do not start the work in this space. Move outdoors or to a well-vented area away from doors, windows, and ignition sources.",
            "For welding, spraying, solvent, or epoxy work, use local exhaust at the source. Never weld or spray inside a tank, drum, or other confined space without trained help.",
            "Keep flames, sparks, and smoking away from solvents and dust. Keep a fire extinguisher nearby.",
        ]
    elif vent == "local_exhaust":
        if protection == "none":
            verdict = "USE_CORRECT_RESPIRATOR"
            reasons.append("Local exhaust is in use, but this activity still needs breathing protection for fine dust or fume")
            steps = [
                "Keep the exhaust hood or nozzle as close to the work as the maker says and check that air is moving.",
                "Wear a NIOSH-approved N95 for wood and metal dust, or the correct cartridge respirator for fumes, solvents, or epoxy. A dust mask does not stop fumes.",
                "Change filters and cartridges as the maker says. Stop if you smell fumes through the respirator or feel dizzy.",
            ]
        elif info["fume"] and protection in ("n95", "dust_mask"):
            verdict = "USE_CORRECT_RESPIRATOR"
            reasons.append("A dust mask or N95 does not protect against solvent, weld, or epoxy fumes")
            steps = [
                "Use the respirator cartridge the maker lists for this fume or solvent, with a good face seal.",
                "Keep local exhaust running at the source and ventilate the space.",
                "Stop and go to fresh air if you smell fumes, feel dizzy, or have a headache.",
            ]
        elif protection == "dust_mask":
            verdict = "USE_CORRECT_RESPIRATOR"
            reasons.append("A loose dust mask does not seal well against fine dust")
            warnings.append("Use a fitted NIOSH-approved N95 rather than a loose dust mask.")
            steps = [
                "Use a fitted NIOSH-approved N95 or better for fine dust. Check the seal on your face.",
                "Keep local exhaust at the source and check that air is moving.",
                "Do not dry sweep dust; use wet cleaning or a HEPA vacuum.",
            ]
        else:
            verdict = "CONTROL_IN_PLACE_CHECK_AGAIN"
            reasons.append("Local exhaust and breathing protection are recorded, so the main controls are in place")
            warnings.append("This is still not a certified safe exposure level. Check airflow, filters, and fit each time.")
            steps = [
                "Confirm the exhaust pulls air away from your breathing zone and vents away from other people and openings.",
                "Wear the respirator fitted and keep the area clear of other people, children, and pets.",
                "Stop and go to fresh air for dizziness, headache, coughing, or fumes you can smell.",
            ]
    elif vent == "outdoor":
        if info["fume"]:
            verdict = "USE_CORRECT_RESPIRATOR"
            reasons.append("Outdoor work lowers fume build-up, but welding, solvent, spray, or epoxy fume still needs the right respirator")
            steps = [
                "Stay upwind and keep bystanders away. Never work in a confined space or near air intakes.",
                "Wear the respirator the maker lists for this fume or solvent. A cloth or dust mask is not enough.",
                "Keep ignition sources away from solvents and spray, and use local exhaust when the maker says so.",
            ]
        elif protection in ("none", "dust_mask"):
            verdict = "USE_CORRECT_RESPIRATOR"
            reasons.append("Loose dust and fine particles still reach your lungs outdoors")
            steps = [
                "Wear a fitted NIOSH-approved N95 for sanding, sawing, or grinding.",
                "Stand so the wind carries dust away from you and others, and keep children and pets back.",
                "Clean up with wet methods or a HEPA vacuum, not dry sweeping.",
            ]
        else:
            verdict = "CONTROL_IN_PLACE_CHECK_AGAIN"
            reasons.append("Outdoor work and breathing protection are recorded, so the main controls are in place")
            warnings.append("Outdoors is not automatically safe. Watch the wind and keep bystanders away.")
            steps = [
                "Work upwind so dust and fume move away from you and other people.",
                "Keep the respirator fitted and replace it when dirty or hard to breathe through.",
                "Stop and go to fresh air for dizziness, headache, or coughing.",
            ]
    else:
        # No local exhaust: open door, fan in window, or no ventilation.
        if info["source_exhaust"]:
            verdict = "NEEDS_LOCAL_EXHAUST"
            reasons.append("This activity makes dust or fume at the source, so local exhaust is the first control")
            steps = [
                "Use local exhaust at the source, such as a dust hose at the tool or a fume hood near the work. A fan in a window only moves air around.",
                "If you cannot use local exhaust, move the work outdoors and keep people and ignition sources clear.",
                "Wear a fitted NIOSH-approved N95 for dust or the correct cartridge respirator for fumes. A dust mask does not stop fumes.",
            ]
        else:
            verdict = "IMPROVE_VENTILATION"
            steps = [
                "Open a door or window and use a fan to move air out of the space before and during work.",
                "Wear the correct respirator for the task and keep people, children, and pets out of the area.",
                "Stop if fumes build up or anyone feels dizzy or has a headache.",
            ]
        if protection == "dust_mask" and info["fume"]:
            warnings.append("A dust mask does not protect against fumes or solvents.")
        elif protection == "none":
            warnings.append("No breathing protection is recorded for this dusty or fume-making task.")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    state = _state(workspace)
    assessment_id = f"assessment-{int(state.get('next_assessment', 1))}"
    state["next_assessment"] = int(state.get("next_assessment", 1)) + 1
    row = {
        "id": assessment_id,
        "activity": key,
        "activity_label": info["label"],
        "hazard": info["hazard"],
        "ventilation": vent,
        "ppe": protection,
        "enclosed": bool(enclosed),
        "verdict": verdict,
        "reasons": reasons,
        "warnings": warnings,
        "steps": steps,
        "recorded_at": common.now_iso(current),
    }
    state.setdefault("assessments", []).append(row)
    state["assessments"] = state["assessments"][-200:]
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"{assessment_id} saved: {verdict}. OffGrid does not measure your air and cannot certify a safe exposure level.",
        "assessment": row,
        "plain": f"{info['label']} makes {info['hazard']}. Verdict: {verdict}.",
        "steps": steps,
        "warnings": warnings,
        "safety": _card(),
        "note": "A planning screen only. It does not measure air quality or replace a qualified ventilation or occupational-safety check.",
    }


def history(workspace: Any) -> List[Dict[str, Any]]:
    return list(_state(workspace).get("assessments") or [])


def status(workspace: Any) -> Dict[str, Any]:
    rows = history(workspace)
    latest = rows[-1] if rows else None
    return {
        "configured": bool(rows),
        "count": len(rows),
        "latest": latest,
        "message": (f"Latest workshop air screen: {latest['verdict']} ({latest['id']})" if latest else "No workshop air screen yet. Run: offgrid workshop-air assess sanding_wood --ventilation fan_window --ppe n95"),
        "note": "A local screen only. It never certifies a safe air exposure level.",
        "safety": _card(),
    }


def format_assessment(result: Mapping[str, Any]) -> List[str]:
    row = result["assessment"]
    lines = [
        "Workshop Dust & Fume Guard (local screen)",
        f"Assessment: {row['id']}  |  Activity: {row['activity_label']}  |  Hazard: {row['hazard']}",
        f"Ventilation: {row['ventilation']}  |  PPE: {row['ppe']}  |  Enclosed: {'yes' if row['enclosed'] else 'no'}  |  Verdict: {row['verdict']}",
        "Plain: " + str(result.get("plain") or ""),
        "Do this:",
    ]
    lines.extend("  - " + step for step in result.get("steps") or row.get("steps") or [])
    for warning in result.get("warnings") or row.get("warnings") or []:
        lines.append("Warning: " + warning)
    if row.get("reasons"):
        lines.append("Reasons: " + "; ".join(row["reasons"]))
    lines.append("Note: " + str(result.get("note") or ""))
    for line in safety_cards.format_card(result.get("safety") or _card()):
        lines.append(line)
    return lines
