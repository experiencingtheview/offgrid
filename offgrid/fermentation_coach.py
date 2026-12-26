"""Fermentation & Preservation Coach with strict sourced safety.

This coach checks preservation methods against official safety rules. It does
not create tested recipes, processing times, or pressure settings. It refuses
known-dangerous methods and requires a tested recipe from an official or
university extension source before you log a batch. All sources are checked
on a date and go stale after 365 days.
"""

from __future__ import annotations

import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from . import round10_common as common, safety_cards

FILENAME = "fermentation_coach.json"
FOOD_TYPES = (
    "fruit",
    "tomato",
    "jam_jelly",
    "pickled_vegetable",
    "low_acid_vegetable",
    "meat_fish",
    "soup_stock",
    "fermented_vegetable",
    "herbs",
)
METHODS = (
    "water_bath",
    "pressure_canning",
    "pickling",
    "fermenting",
    "drying",
    "freezing",
    "root_cellar",
    "oven",
    "open_kettle",
    "microwave",
    "dishwasher",
    "sun",
)
REFUSED_METHODS = {
    "oven": "Oven canning is not a safe canning method and has caused jar explosions and botulism risk.",
    "open_kettle": "Open-kettle canning does not destroy botulism spores in low-acid food and is not safe.",
    "microwave": "Microwave canning does not heat jars evenly and is not safe.",
    "dishwasher": "Dishwasher canning does not reach or hold the needed temperature and is not safe.",
    "sun": "Sun canning is not a safe preservation method.",
}
HIGH_ACID_FOODS = {"fruit", "tomato", "jam_jelly", "pickled_vegetable"}
LOW_ACID_FOODS = {"low_acid_vegetable", "meat_fish", "soup_stock"}
SOURCE_MAX_AGE_DAYS = 365
TRUSTED_HOST_SUFFIXES = ("usda.gov", "fda.gov", "cdc.gov", "nchfp.uga.edu", "uga.edu", ".edu")
SOURCES = [
    {"authority": "USDA / National Center for Home Food Preservation", "title": "Complete Guide to Home Canning", "url": "https://nchfp.uga.edu/resources/category/usda-guide", "checked_on": safety_cards.CHECKED_ON},
    {"authority": "U.S. Centers for Disease Control and Prevention", "title": "Home-Canned Foods and Botulism Prevention", "url": "https://www.cdc.gov/botulism/prevention/home-canned-foods.html", "checked_on": safety_cards.CHECKED_ON},
    {"authority": "USDA National Institute of Food and Agriculture", "title": "Safely Fermenting Food at Home", "url": "https://www.nifa.usda.gov/sites/default/files/resource/Safely%20Fermenting%20Food%20at%20Home%20508.pdf", "checked_on": safety_cards.CHECKED_ON},
    {"authority": "U.S. Food and Drug Administration", "title": "Canning Tips", "url": "https://www.fda.gov/media/107843/download", "checked_on": safety_cards.CHECKED_ON},
]


class CoachError(common.Round10Error):
    pass


def _state(workspace: Any) -> Dict[str, Any]:
    return common.load_state(workspace, FILENAME, lambda: {"batches": {}, "next_batch": 1, "last_plan": None})


def _card() -> Dict[str, Any]:
    return safety_cards.get_card("preservation")


def _validate_food(food_type: Any) -> str:
    key = str(food_type or "").strip().lower().replace("-", "_").replace(" ", "_")
    if key not in FOOD_TYPES:
        raise CoachError(f"unknown food type {food_type!r}; choose one of: {', '.join(FOOD_TYPES)}")
    return key


def _validate_method(method: Any) -> str:
    key = str(method or "").strip().lower().replace("-", "_").replace(" ", "_")
    if key not in METHODS:
        raise CoachError(f"unknown method {method!r}; choose one of: {', '.join(METHODS)}")
    return key


def plan(food_type: Any, method: Any) -> Dict[str, Any]:
    food = _validate_food(food_type)
    way = _validate_method(method)
    card = _card()
    base: Dict[str, Any] = {
        "food_type": food,
        "method": way,
        "tested_recipe_required": True,
        "sources": SOURCES,
        "safety": card,
        "stop_line": card["stop_line"],
        "note": "OffGrid does not provide processing times, pressure settings, or tested recipes. Use a current tested recipe from an official source, and follow it exactly.",
    }
    if way in REFUSED_METHODS:
        base.update(
            {
                "verdict": "UNSAFE_METHOD_REFUSED",
                "safe_to_proceed": False,
                "plain": "Refused: " + REFUSED_METHODS[way],
                "gates": [
                    "Do not use this method.",
                    "Use a tested recipe and a safe method from USDA/NCHFP: pressure canning for low-acid food, or boiling-water canning for tested high-acid food.",
                ],
            }
        )
        return base
    gates: List[str] = []
    refused_reason = ""
    if way == "water_bath":
        gates.extend(
            [
                "Use only a tested recipe for high-acid food with the stated added acid and jar size.",
                "Process in a boiling-water canner with a rolling boil; check altitude adjustment in the tested recipe.",
                "Do not use boiling-water canning for low-acid vegetables, meat, fish, or soup or stock.",
            ]
        )
        if food in LOW_ACID_FOODS:
            refused_reason = "Boiling-water canning is not safe for low-acid food. Low-acid food needs pressure canning with a tested recipe."
        elif food not in HIGH_ACID_FOODS:
            refused_reason = "This food needs a tested recipe that confirms it is high-acid and safe for boiling-water canning."
    elif way == "pressure_canning":
        gates.extend(
            [
                "Use a pressure canner made for canning, not a pressure cooker or electric multi-cooker.",
                "Use a current tested recipe for the food, jar size, and altitude. Follow venting and pressure steps exactly.",
                "Low-acid vegetables, meat, fish, and soup or stock require pressure canning.",
            ]
        )
        if food in ("jam_jelly",):
            gates.append("Jams and jellies usually use boiling-water canning; use the tested recipe method.")
    elif way == "pickling":
        gates.extend(
            [
                "Use only a tested recipe with a stated vinegar acidity (usually 5%) and tested proportions. Do not change vinegar, food, or water amounts.",
                "Do not use unknown-acidity vinegar or add extra water to a tested recipe.",
                "Process the jars with the tested recipe method for the food and jar size.",
            ]
        )
        if food in ("meat_fish", "soup_stock", "herbs"):
            refused_reason = "This food is not safe for simple pickling. Use a tested recipe for a safe method, or do not preserve it this way."
    elif way == "fermenting":
        gates.extend(
            [
                "Use a tested recipe and keep the vegetable fully under the brine with a food-grade weight.",
                "Do not reduce or skip the salt called for in the tested recipe.",
                "Use food-grade containers. Remove scum or surface mold as the tested recipe says; discard soft, slimy, or bad-smelling food.",
                "Do not ferment meat, fish, or soup at room temperature.",
            ]
        )
        if food in ("meat_fish", "soup_stock", "herbs"):
            refused_reason = "Room-temperature fermentation is not safe for meat, fish, soup or stock, or herbs."
    elif way == "drying":
        gates.extend(
            [
                "Use a tested drying guide for the food. Meat and fish need a tested safe process.",
                "Dry food until it is fully dry as the tested guide says, and store it in a cool, dry, sealed container.",
            ]
        )
    elif way == "freezing":
        gates.extend(
            [
                "Freeze food safely and quickly in clean containers. Keep frozen food at a safe freezer temperature.",
                "Use a tested guide for blanching or preparing the food. Do not refreeze food that thawed warm.",
            ]
        )
    elif way == "root_cellar":
        gates.extend(
            [
                "Use a cool, dark, well-ventilated place. Check stored food often and remove spoiled food.",
                "Use a tested storage guide for the crop. Do not store meat, fish, or cooked soups this way.",
            ]
        )
        if food in ("meat_fish", "soup_stock"):
            refused_reason = "Root-cellaring is not a safe way to store meat, fish, or soup."
    if refused_reason:
        base.update(
            {
                "verdict": "UNSAFE_METHOD_REFUSED",
                "safe_to_proceed": False,
                "plain": "Refused: " + refused_reason,
                "gates": gates,
            }
        )
        return base
    base.update(
        {
            "verdict": "USE_TESTED_RECIPE",
            "safe_to_proceed": True,
            "plain": "The method is not on the refused list, but you must use a current tested recipe from an official or university extension source." + (" " + refused_reason if refused_reason else ""),
            "gates": gates,
            "no_processing_times": True,
        }
    )
    return base


def _validate_recipe_source(source_url: Any, checked_on: Any, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    url = common.validate_https_url(source_url, "recipe source URL")
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if not any(host == suffix.lstrip(".") or host.endswith("." + suffix.lstrip(".")) for suffix in TRUSTED_HOST_SUFFIXES):
        raise CoachError("recipe source must be an official agency (.gov), NCHFP, or a university extension (.edu) page. Other sites are refused for strict safety.")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    today = current.date()
    checked = common.parse_date(checked_on, "checked on")
    if checked > today:
        raise CoachError("checked on date cannot be in the future")
    age = (today - checked).days
    if age > SOURCE_MAX_AGE_DAYS:
        raise CoachError(f"recipe source check is {age} days old; check a current source within {SOURCE_MAX_AGE_DAYS} days")
    return {"url": url, "host": host, "checked_on": checked.isoformat(), "age_days": age, "max_age_days": SOURCE_MAX_AGE_DAYS}


def log_batch(
    workspace: Any,
    food_type: Any,
    method: Any,
    recipe_source_url: Any,
    checked_on: Any,
    *,
    batch_name: str = "",
    recipe_title: str = "",
    notes: str = "",
    altitude_ft: Any = 0,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    checked_plan = plan(food_type, method)
    if not checked_plan["safe_to_proceed"]:
        raise CoachError(checked_plan["plain"] + " Batch was not saved.")
    source = _validate_recipe_source(recipe_source_url, checked_on, now=now)
    food = _validate_food(food_type)
    way = _validate_method(method)
    altitude = common.as_number(altitude_ft, "altitude", low=0.0, high=30000.0)
    current = now or datetime.now(timezone.utc)
    state = _state(workspace)
    batch_id = f"batch-{int(state.get('next_batch', 1))}"
    state["next_batch"] = int(state.get("next_batch", 1)) + 1
    batch = {
        "id": batch_id,
        "batch_name": common.clean_text(batch_name, 100, "batch name"),
        "food_type": food,
        "method": way,
        "recipe_title": common.clean_text(recipe_title, 160, "recipe title"),
        "recipe_source_url": source["url"],
        "source_checked_on": source["checked_on"],
        "altitude_ft": round(altitude, 0),
        "notes": common.clean_text(notes, 500, "notes"),
        "logged_at": common.now_iso(current),
        "verdict": checked_plan["verdict"],
        "gates": checked_plan["gates"],
    }
    state.setdefault("batches", {})[batch_id] = batch
    state["last_plan"] = {"food_type": food, "method": way, "verdict": checked_plan["verdict"], "at": common.now_iso(current)}
    common.save_state(workspace, FILENAME, state)
    return {
        "message": f"Preservation batch {batch_id} logged for {food} with {way}. You confirmed a current trusted recipe source; OffGrid did not verify the recipe process.",
        "batch": batch,
        "plan": checked_plan,
        "source": source,
        "sources": SOURCES,
        "safety": _card(),
    }


def batches(workspace: Any) -> List[Dict[str, Any]]:
    state = _state(workspace)
    return [state["batches"][key] for key in sorted(state.get("batches") or {})]


def status(workspace: Any) -> Dict[str, Any]:
    rows = batches(workspace)
    state = _state(workspace)
    return {
        "configured": bool(rows or state.get("last_plan")),
        "batches": rows,
        "count": len(rows),
        "last_plan": state.get("last_plan"),
        "sources": SOURCES,
        "note": "Strict sourced safety: no invented recipes or times. Food that is bulging, leaking, smells bad, or looks spoiled must not be tasted. When in doubt, throw it out.",
        "safety": _card(),
    }


def format_plan(report: Mapping[str, Any]) -> List[str]:
    lines = [
        "Fermentation & Preservation Coach",
        f"Food type: {report['food_type']}  |  Method: {report['method']}  |  Verdict: {report['verdict']}",
        str(report["plain"]),
        "Safety gates:",
    ] + ["  - " + gate for gate in report.get("gates", [])]
    if report.get("tested_recipe_required"):
        lines.append("Tested recipe required: yes. OffGrid does not supply processing times or pressure settings.")
    lines.append("Sources (checked %s):" % safety_cards.CHECKED_ON)
    for source in report.get("sources", []):
        lines.append(f"  - {source['authority']}: {source['title']} - {source['url']}")
    lines.append(report["stop_line"])
    for line in safety_cards.format_card(report.get("safety") or _card()):
        lines.append(line)
    return lines


def format_batch(result: Mapping[str, Any]) -> List[str]:
    batch = result["batch"]
    lines = [
        result["message"],
        f"Batch: {batch['id']} {batch.get('batch_name') or batch['food_type']} ({batch['method']}) at {batch['logged_at']}",
        f"Recipe source: {batch['recipe_source_url']} (checked {batch['source_checked_on']})",
        f"Altitude: {int(batch['altitude_ft'])} ft",
    ]
    if batch.get("notes"):
        lines.append("Notes: " + batch["notes"])
    lines.extend(format_plan(result["plan"]))
    return lines
