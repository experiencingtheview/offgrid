"""Insect & Pest ID + Response: a shortlist from traits, then safe response.

This is not a photo ID, medical advice, or a pesticide guide. It matches
traits you pick to a short list of common pests with capped confidence, then
shows safe response steps and official sources. It refuses to name a pest with
certainty and supports calling a professional or emergency services.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

from . import round10_common as common, safety_cards

FILENAME = "pest_id_response.json"
TRAITS = (
    "wings", "jumping", "eight_legs", "many_legs", "hard_shell", "stinger",
    "bites", "droppings", "wood_damage", "food_damage", "standing_water",
    "night", "indoor", "outdoor", "garden", "small", "large", "flying", "crawling",
)
WHERE_OPTIONS = ("home", "bedroom", "kitchen", "bathroom", "garden", "yard", "rig", "wood", "water", "animal", "unknown")
PESTS: Dict[str, Dict[str, Any]] = {
    "mosquito": {"name": "Mosquito", "traits": {"wings", "flying", "bites", "standing_water", "outdoor", "small", "night"}, "response": "Remove standing water. Cover skin and use screens. Use only EPA-registered repellent as the label says. Seek medical care for fever or severe symptoms."},
    "tick": {"name": "Tick", "traits": {"eight_legs", "bites", "outdoor", "small", "crawling"}, "response": "Remove an attached tick with fine tweezers, pulling straight up. Do not crush or burn it. Clean the area. See a clinician if you feel unwell or get a rash or fever."},
    "bedbug": {"name": "Bed bug", "traits": {"bites", "indoor", "small", "crawling", "night"}, "response": "Look in mattress seams and bed frame cracks. Wash and dry bedding on hot as the label or guidance says. Ask a qualified pest professional; do not use outdoor pesticides indoors."},
    "cockroach": {"name": "Cockroach", "traits": {"indoor", "crawling", "bites", "night", "small", "food_damage"}, "response": "Remove food and water, seal cracks, and clean crumbs. Use bait or traps as labeled, or call a pest professional. Keep children and pets away from products."},
    "ant": {"name": "Ant", "traits": {"crawling", "many_legs", "indoor", "outdoor", "small", "food_damage"}, "response": "Clean food spills and seal openings. Use ant bait as labeled or ask an extension office. Do not spray pesticide around food."},
    "termite": {"name": "Termite", "traits": {"wood_damage", "crawling", "indoor", "outdoor", "small", "wings"}, "response": "Do not break open mud tubes or spray randomly. Keep wood dry and away from soil. Call a qualified termite inspector."},
    "wasp_hornet": {"name": "Wasp or hornet", "traits": {"wings", "flying", "stinger", "bites", "outdoor", "indoor", "large"}, "response": "Stay calm and move away slowly. Do not swat or block the nest. Call a qualified professional for a nest near a door or home. Get emergency help for trouble breathing or swelling."},
    "rodent": {"name": "Rodent (mouse or rat)", "traits": {"droppings", "food_damage", "indoor", "outdoor", "small", "night", "large", "wood_damage"}, "response": "Do not sweep or vacuum droppings. Keep children and pets away. Wear gloves and wet the area with disinfectant before cleanup. Trap or call a professional; seal entry holes."},
    "stored_product_pest": {"name": "Pantry moth or beetle", "traits": {"indoor", "small", "wings", "food_damage"}, "response": "Find and discard infested food in a sealed bag. Clean shelves and store dry food in sealed containers. Check new packages before bringing them inside."},
    "scorpion": {"name": "Scorpion", "traits": {"eight_legs", "stinger", "hard_shell", "night", "indoor", "outdoor", "crawling", "large"}, "response": "Do not touch it with bare hands. Shake out shoes and bedding. Call a qualified professional for indoor sightings. Get medical help for a sting with severe symptoms."},
    "unknown": {"name": "Unknown pest", "traits": set(), "response": "Keep people and pets away. Do not touch or corner it. Take a clear photo from a safe distance if you can. Ask a local extension office or qualified pest professional for an ID."},
}
TRAIT_ALIASES = {"legs": "many_legs", "fly": "flying", "flies": "flying", "sting": "stinger", "poop": "droppings", "droppings": "droppings", "wood": "wood_damage", "food": "food_damage"}


class PestError(common.Round10Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"identifications": [], "responses": []})


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("pest_response")


def _traits(values: Any) -> List[str]:
    if isinstance(values, str):
        raw = [part.strip().lower().replace("-", "_").replace(" ", "_") for part in values.split(",") if part.strip()]
    else:
        raw = [str(part).strip().lower().replace("-", "_").replace(" ", "_") for part in (values or []) if str(part).strip()]
    out: List[str] = []
    for part in raw:
        key = TRAIT_ALIASES.get(part, part)
        if key not in TRAITS:
            raise PestError(f"unknown trait {part!r}; choose from: {', '.join(TRAITS)}")
        if key not in out:
            out.append(key)
    if not out:
        raise PestError("give at least one trait, for example: --traits wings,bites,standing_water --where yard")
    return out


def identify(workspace: Any, traits: Any, *, where: str = "unknown", now: Optional[datetime] = None) -> Dict[str, Any]:
    picked = _traits(traits)
    place = str(where or "unknown").strip().lower()
    if place not in WHERE_OPTIONS:
        raise PestError(f"where must be one of: {', '.join(WHERE_OPTIONS)}")
    scored: List[Dict[str, Any]] = []
    for key, row in PESTS.items():
        if key == "unknown":
            continue
        base = set(row["traits"])
        matches = sorted(base.intersection(picked))
        if place in base:
            matches.append("where:" + place)
        if not set(picked).intersection(base) and place not in base:
            continue
        score = len(set(picked).intersection(base)) + (1 if place in base else 0)
        confidence = round(min(0.75, 0.35 + 0.08 * score), 2)
        scored.append({"pest": key, "name": row["name"], "confidence": confidence, "matches": matches})
    scored.sort(key=lambda row: (-row["confidence"], row["pest"]))
    candidates = scored[:3]
    if not candidates:
        candidates = [{"pest": "unknown", "name": PESTS["unknown"]["name"], "confidence": 0.25, "matches": []}]
    record = {
        "id": f"pest-id-{len(_state(workspace).get('identifications') or []) + 1}",
        "traits": picked,
        "where": place,
        "candidates": candidates,
        "confidence_cap": 0.75,
        "note": "This is a shortlist from traits you picked, not a photo ID or a certain identification. Confirm with a local extension office or qualified person before treatment.",
        "at": common.now_iso(now),
    }
    state = _state(workspace)
    state["identifications"] = (list(state.get("identifications") or []) + [record])[-50:]
    state["last_identification"] = record
    common.save_state(workspace, FILENAME, state)
    lines = ", ".join(f"{row['name']} ({int(row['confidence'] * 100)}%)" for row in candidates)
    return {
        "message": f"Possible matches: {lines}. This is not a certain ID.",
        "identification": record,
        "next_step": "Run: offgrid pest-response respond PEST [safe flags] to get safe response steps.",
        "safety": _card(),
    }


def respond(
    workspace: Any,
    pest: str,
    *,
    exposed: bool = False,
    breathing_trouble: bool = False,
    embedded: bool = False,
    droppings: bool = False,
    heavy: bool = False,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    key = str(pest or "").strip().lower().replace("-", "_").replace(" ", "_")
    if key not in PESTS:
        raise PestError(f"unknown pest {pest!r}; choose one of: {', '.join(PESTS)}")
    row = PESTS[key]
    emergency = bool(breathing_trouble or (exposed and key == "wasp_hornet" and heavy))
    urgent = embedded and key == "tick"
    steps: List[str] = []
    if emergency:
        verdict = "EMERGENCY"
        plain = "Trouble breathing, face or throat swelling, or a severe sting reaction is an emergency. Call your local emergency number now."
        steps = ["Call your local emergency number now.", "Do not drive yourself if you feel faint or have trouble breathing.", "Keep the person still and stay with them until help comes."]
    elif urgent:
        verdict = "SEE_A_CLINICIAN"
        plain = "An attached tick needs careful removal. Do not crush, burn, or twist it."
        steps = ["Use fine tweezers and pull straight up close to the skin.", "Clean the bite area and your hands.", "See a clinician if you feel unwell or get a rash or fever."]
    elif key == "unknown":
        verdict = "ASK_FOR_ID"
        plain = "Keep people and pets away. Do not touch or corner the pest."
        steps = ["Take a clear photo from a safe distance if you can.", "Ask a local extension office or qualified pest professional for an ID.", "Do not use a pesticide until you know the pest and read the label."]
    else:
        verdict = "SAFE_RESPONSE"
        plain = f"Likely {row['name']}: use prevention first and avoid touching the pest."
        steps = [row["response"], "Keep children and pets away from traps and pesticides.", "Use only EPA-registered products exactly as the label says, or call a qualified professional."]
        if droppings or (key == "rodent"):
            steps.insert(0, "Do not sweep or vacuum droppings. Wear gloves, wet the area with a disinfectant, and follow CDC cleanup steps.")
        if heavy:
            steps.append("For a heavy infestation or damage, ask a qualified pest professional for help.")
    if exposed and not emergency:
        steps.append("If you were bitten or stung, watch for trouble breathing or swelling. Get medical help for severe symptoms.")
    steps.append("This is not medical advice or a pesticide recommendation.")
    card = _card()
    record = {
        "id": f"pest-response-{len(_state(workspace).get('responses') or []) + 1}",
        "pest": key,
        "pest_name": row["name"],
        "verdict": verdict,
        "plain": plain,
        "steps": steps,
        "flags": {"exposed": bool(exposed), "breathing_trouble": bool(breathing_trouble), "embedded": bool(embedded), "droppings": bool(droppings), "heavy": bool(heavy)},
        "emergency": emergency,
        "at": common.now_iso(now),
        "stop_line": card["stop_line"],
    }
    state = _state(workspace)
    state["responses"] = (list(state.get("responses") or []) + [record])[-50:]
    state["last_response"] = record
    common.save_state(workspace, FILENAME, state)
    return {"message": f"{row['name']}: {verdict}. {plain}", "response": record, "safety": card}


def list_pests() -> List[Dict[str, str]]:
    return [{"id": key, "name": row["name"]} for key, row in PESTS.items()]


def history(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    return {
        "identifications": list(state.get("identifications") or []),
        "responses": list(state.get("responses") or []),
        "note": "Local history only. No photos or personal data are stored.",
    }


def status(workspace: Any) -> Dict[str, Any]:
    state = _state(workspace)
    return {
        "configured": bool(state.get("last_identification") or state.get("last_response")),
        "last_identification": state.get("last_identification"),
        "last_response": state.get("last_response"),
        "count": len(state.get("identifications") or []) + len(state.get("responses") or []),
        "safety": _card(),
        "note": "Not a photo ID and not medical advice. No images are stored.",
    }


def format_identification(report: Mapping[str, Any]) -> List[str]:
    row = report["identification"]
    lines = [
        "Insect & Pest ID + Response",
        f"Traits: {', '.join(row['traits'])}  |  Where: {row['where']}",
        "Possible matches (capped below certainty):",
    ]
    for item in row["candidates"]:
        lines.append(f"  - {item['name']}: {int(item['confidence'] * 100)}% ({', '.join(item['matches']) or 'weak match'})")
    lines.extend(["Note: " + row["note"], str(report.get("next_step") or ""), "OffGrid does not identify pests from photos and does not store images."])
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines


def format_response(report: Mapping[str, Any]) -> List[str]:
    row = report["response"]
    lines = [
        "Insect & Pest ID + Response",
        f"Pest: {row['pest_name']}  |  Response level: {row['verdict']}",
        row["plain"],
        "Safe steps:",
    ] + ["  - " + step for step in row["steps"]] + [row["stop_line"]]
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines
