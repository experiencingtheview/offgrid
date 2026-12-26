"""Solar Cooking Planner with food-safety minimums.

Estimates come only from user inputs and labelled planning factors. The tool
never promises that a solar cooker will reach a safe temperature. A food
thermometer and the USDA FSIS minimum internal temperatures decide whether
food is safe to eat.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from . import round14_common as common
from . import safety_cards

FOODS: Dict[str, Dict[str, Any]] = {
    "poultry": {"label": "Poultry (whole, parts, ground, stuffing)", "target_f": 165, "base_minutes": 120, "rest_minutes": 0},
    "ground_meat": {"label": "Ground meat (beef, pork, lamb, wild game)", "target_f": 160, "base_minutes": 90, "rest_minutes": 0},
    "beef_pork_fish": {"label": "Whole cuts, fish, fresh ham", "target_f": 145, "base_minutes": 75, "rest_minutes": 3},
    "leftovers": {"label": "Leftovers and casseroles", "target_f": 165, "base_minutes": 60, "rest_minutes": 0},
    "egg_dishes": {"label": "Egg dishes (frittata, quiche)", "target_f": 160, "base_minutes": 45, "rest_minutes": 0},
    "vegetables": {"label": "Vegetables and meatless stews", "target_f": 165, "base_minutes": 60, "rest_minutes": 0},
}
COOKERS = {"box": 1.0, "panel": 1.2, "parabolic": 0.8}
WINDS = {"low": 1.0, "medium": 1.25, "high": 1.6}
LOADS = {"small": 0.8, "medium": 1.0, "large": 1.4}
USABLE_SUN_FACTOR = 0.65


def _factor(value: Any, table: Mapping[str, float], field: str) -> tuple[str, float]:
    key = str(value or "").strip().lower()
    if key not in table:
        raise common.Round14Error(f"{field} must be one of: {', '.join(table)}")
    return key, table[key]


def roughly_usable_sun_hours(sun_hours: Any) -> tuple[float, float]:
    sun = common.as_number(sun_hours, "sun hours", low=0.0, high=16.0)
    return sun, round(sun * USABLE_SUN_FACTOR, 2)


def estimate_cook_minutes(
    food: str,
    cooker: str,
    *,
    wind: str = "low",
    load: str = "medium",
    ambient_f: Any = 70,
) -> Dict[str, Any]:
    food_key = str(food or "").strip().lower()
    if food_key not in FOODS:
        raise common.Round14Error(f"food must be one of: {', '.join(FOODS)}")
    cooker_key, cooker_factor = _factor(cooker, COOKERS, "cooker")
    wind_key, wind_factor = _factor(wind, WINDS, "wind")
    load_key, load_factor = _factor(load, LOADS, "load")
    ambient = common.as_number(ambient_f, "ambient temperature", low=-40.0, high=130.0)
    if ambient < 50:
        ambient_factor = 1.5
    elif ambient < 70:
        ambient_factor = 1.2
    else:
        ambient_factor = 1.0
    info = FOODS[food_key]
    minutes = info["base_minutes"] * cooker_factor * wind_factor * load_factor * ambient_factor
    return {
        "food": food_key,
        "cooker": cooker_key,
        "wind": wind_key,
        "load": load_key,
        "ambient_f": ambient,
        "ambient_factor": ambient_factor,
        "factors": {
            "base_minutes": info["base_minutes"],
            "cooker": cooker_factor,
            "wind": wind_factor,
            "load": load_factor,
            "ambient": ambient_factor,
        },
        "estimated_minutes": round(minutes, 1),
        "estimated_hours": round(minutes / 60.0, 2),
        "target_f": info["target_f"],
        "target_c": round((info["target_f"] - 32) * 5 / 9, 1),
        "rest_minutes": info["rest_minutes"],
        "label": info["label"],
    }


def assess(
    *,
    food: str,
    cooker: str,
    sun_hours: Any,
    ambient_f: Any = 70,
    wind: str = "low",
    load: str = "medium",
    measured_temp_f: Optional[Any] = None,
    start_temp_f: Optional[Any] = None,
    keep_cold: bool = True,
) -> Dict[str, Any]:
    est = estimate_cook_minutes(food, cooker, wind=wind, load=load, ambient_f=ambient_f)
    sun, usable = roughly_usable_sun_hours(sun_hours)
    measured = None
    if measured_temp_f not in (None, ""):
        measured = common.as_number(measured_temp_f, "measured temperature", low=-40.0, high=300.0)
    start_temp = None
    if start_temp_f not in (None, ""):
        start_temp = common.as_number(start_temp_f, "start temperature", low=-40.0, high=200.0)

    enough_sun = est["estimated_hours"] <= usable
    if measured is not None:
        done = measured >= est["target_f"]
        verdict = "SAFE_MINIMUM_REACHED" if done else "NOT_DONE"
        verdict_text = (
            f"Measured {measured} F meets the {est['target_f']} F minimum for {est['label']}. "
            + (f"Let it rest {est['rest_minutes']} minutes before carving or eating. " if est["rest_minutes"] else "")
            + "Hold hot food at 140 F or above, or refrigerate within 2 hours (1 hour above 90 F)."
            if done
            else f"Measured {measured} F is below the {est['target_f']} F minimum for {est['label']}. Do not eat it yet."
        )
        next_step = (
            "Keep it hot at 140 F or above until serving, or cool it in shallow containers and refrigerate within 2 hours."
            if done
            else "Keep cooking or use another safe cooking method. Check again with the thermometer in the thickest part."
        )
    else:
        verdict = "PLAN_OK_USE_THERMOMETER" if enough_sun else "NOT_ENOUGH_SUN_TODAY"
        verdict_text = (
            f"Estimated time fits the usable sun window. This is only an estimate: check with a food thermometer that the food reaches {est['target_f']} F."
            if enough_sun
            else f"Estimated {est['estimated_hours']} hours needed, but the usable sun window is only {usable} hours. Do not start a perishable food you cannot finish safely today."
        )
        next_step = (
            f"Start with cold food, keep the lid closed, and check the thickest part with a food thermometer for {est['target_f']} F before eating."
            if enough_sun
            else "Use another safe cooking method, or pick a smaller load, a faster cooker, or a sunnier day."
        )

    notes: List[str] = []
    if start_temp is not None:
        if start_temp >= 140:
            notes.append("Start temperature is at or above 140 F. Keep the food hot and do not let it cool into the danger zone.")
        elif start_temp > 40:
            notes.append("Start temperature is in the 40 F to 140 F danger zone. Keep perishable food cold until it goes into the cooker.")
        elif not keep_cold and start_temp <= 40:
            notes.append("Warm food for a shorter cook only when it has stayed cold until now. Never leave it out at room temperature to pre-warm.")
    else:
        notes.append("Keep perishable food at 40 F or below until it goes into the cooker.")
    if not keep_cold:
        notes.append("You marked that food was not kept cold. If it sat above 40 F for more than 2 hours (1 hour above 90 F), throw it out.")
    notes.append("Never partly cook food in a solar cooker and finish it later. Cook it fully in one go or use another safe method.")
    notes.append("When in doubt, throw it out. Do not taste food that sat too long in the danger zone (more than 2 hours, or 1 hour above 90 F).")
    notes.append("Planning factors are conservative assumptions, not tested cooker times. Check your cooker's maker instructions and test with a thermometer.")

    return {
        "schema": "offgrid.solar-cooking/1",
        "food": est["food"],
        "food_label": est["label"],
        "cooker": est["cooker"],
        "target_f": est["target_f"],
        "target_c": est["target_c"],
        "rest_minutes": est["rest_minutes"],
        "sun_hours": sun,
        "usable_sun_hours": usable,
        "usable_sun_factor": USABLE_SUN_FACTOR,
        "estimated_minutes": est["estimated_minutes"],
        "estimated_hours": est["estimated_hours"],
        "estimated_cook_hours": est["estimated_hours"],
        "enough_sun": enough_sun,
        "measured_temp_f": measured,
        "verdict": verdict,
        "verdict_text": verdict_text,
        "next_step": next_step,
        "notes": notes,
        "factors": est["factors"],
        "assumptions": "Planning factors: cooker (box 1.0, panel 1.2, parabolic 0.8), wind (low 1.0, medium 1.25, high 1.6), load (small 0.8, medium 1.0, large 1.4), ambient under 50 F x1.5 and under 70 F x1.2, usable sun 65% of forecast sun hours. Base times are planning assumptions.",
        "sources": safety_cards.get_card("solar_cooking")["sources"],
        "safety": safety_cards.get_card("solar_cooking"),
    }


def format_plan(report: Mapping[str, Any]) -> List[str]:
    lines = [
        "Solar Cooking Planner",
        f"Food: {report['food_label']}  |  Cooker: {report['cooker']}",
        f"Safe minimum internal temperature: {report['target_f']} F ({report['target_c']} C)" + (f"; rest {report['rest_minutes']} min" if report["rest_minutes"] else ""),
        f"Forecast sun: {report['sun_hours']} h  |  Usable sun (65% planning factor): {report['usable_sun_hours']} h",
        f"Estimated cook time: {report['estimated_hours']} h ({report['estimated_minutes']} min) - planning estimate only",
        f"Verdict: {report['verdict']}",
        str(report["verdict_text"]),
        "Next step: " + str(report["next_step"]),
        "Food-safety notes:",
    ]
    lines.extend("  - " + note for note in report["notes"])
    lines.append("Assumptions: " + str(report["assumptions"]))
    lines.extend(safety_cards.format_card(report["safety"]))
    return lines
