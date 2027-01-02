"""Offline field mode: safe emergency cards, checklists, speech and power rules.

This module is the pure-stdlib backend for a hands-free field view in the
OffGrid Command Center.  It holds short, conservative guidance for first aid,
water, fire and power; field checklists that link to existing learning topics,
library collections and saved guides; a small reader with next, previous,
repeat and stop navigation; text matching for voice commands; optional local
speech through :mod:`offgrid.local_tts`; and a low-battery/high-heat rule for
pausing heavy model jobs.

Nothing here uses the network.  Speech is made only by a local engine, and an
unavailable engine returns a clear result instead of pretending to speak.
This is general guidance, not medical or professional advice.
"""

from __future__ import annotations

import copy
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import local_tts
from .field_reviews import (
    FIELD_REVIEW_MAX_AGE_DAYS,
    FIELD_REVIEWED_AT,
    effective_field_reviewed_at,
)

MAX_VOICE_INPUT_CHARS = 200
MAX_SPEECH_CHARS = 600
MAX_ID_CHARS = 80
MAX_RAW_CHARS = 120
MAX_MESSAGE_CHARS = 300
MAX_PLAIN_TEXT_CHARS = 24_000
MAX_AUDIO_BYTES = 16 * 1024 * 1024

# Curated cards and checklists are reviewed by the maintainers.  The payload
# exposes this date so the page can warn when guidance needs a fresh review.
# The date can be replaced by a newer confirmed local review date.

# Conservative defaults.  A phone or laptop pauses heavy model jobs at or
# below 20% battery (unless it is charging) or at 40 C, and waits for more
# headroom before it resumes.
LOW_BATTERY_PAUSE_PERCENT = 20.0
LOW_BATTERY_RESUME_PERCENT = 30.0
HIGH_TEMPERATURE_PAUSE_C = 40.0
HIGH_TEMPERATURE_RESUME_C = 35.0

CARD_DISCLAIMER = (
    "This is general guidance only, not medical or professional advice. "
    "It does not replace training, the official manual, or local emergency services."
)

FIRST_AID_CALL_FIRST = (
    "Call local emergency services first for heavy bleeding, trouble breathing, "
    "chest pain, a bad head injury, or poisoning. If you are not sure, call. "
    "Follow dispatcher instructions."
)

VOICE_COMMANDS: Tuple[Dict[str, str], ...] = (
    {"phrase": "next", "intent": "next", "target": ""},
    {"phrase": "previous", "intent": "previous", "target": ""},
    {"phrase": "repeat", "intent": "repeat", "target": ""},
    {"phrase": "stop", "intent": "stop", "target": ""},
    {"phrase": "emergency", "intent": "emergency", "target": ""},
    {"phrase": "first aid", "intent": "first_aid", "target": "first_aid"},
    {"phrase": "water", "intent": "water", "target": "water"},
    {"phrase": "fire", "intent": "fire", "target": "fire"},
    {"phrase": "power", "intent": "power", "target": "power"},
)

_SECRET_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{4,}"),
    re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|password|passwd|pwd|access[_-]?key)\b"
        r"\s*[:=]\s*['\"]?[^\s'\",;]{3,}"
    ),
    re.compile(r"(?i)\b(?:sk|pk|ghp|gho|ghs|github_pat)[-_][A-Za-z0-9_-]{8,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
)

_VOICE_RULES: Tuple[Tuple[str, re.Pattern, Optional[str]], ...] = (
    ("stop", re.compile(r"\b(?:stop|cancel|quiet|silence|hush)\b"), None),
    ("next", re.compile(r"\b(?:next|forward|continue|go\s+on|move\s+on)\b"), None),
    ("previous", re.compile(r"\b(?:previous|back|go\s+back)\b"), None),
    ("repeat", re.compile(r"\b(?:repeat|again|say\s+again|read\s+again)\b"), None),
    (
        "first_aid",
        re.compile(r"\b(?:first[\s-]*aid|medical|injury|injured|bleeding|cpr)\b"),
        "first_aid",
    ),
    ("water", re.compile(r"\b(?:water|drink|drinking|boil|purif\w*)\b"), "water"),
    ("fire", re.compile(r"\b(?:fire|smoke|flame|flames|burn\w*)\b"), "fire"),
    (
        "power",
        re.compile(r"\b(?:power|electric\w*|generator|battery|solar|outage|shock)\b"),
        "power",
    ),
    ("emergency", re.compile(r"\b(?:emergency|help|sos|urgent)\b"), None),
)


class FieldModeError(ValueError):
    """A field-mode input was empty, too long, or outside its safe range."""


# ---------------------------------------------------------------------------
# Text cleaning and redaction
# ---------------------------------------------------------------------------

def _strip_controls(text: str, *, keep_newlines: bool = False) -> str:
    out: List[str] = []
    for ch in text:
        code = ord(ch)
        if ch == "\r":
            out.append("\n" if keep_newlines else " ")
        elif ch == "\n":
            out.append("\n" if keep_newlines else " ")
        elif ch == "\t":
            out.append(" ")
        elif code < 32 or code == 127:
            # Drop other control characters completely.
            continue
        else:
            out.append(ch)
    return "".join(out)


def _redact_secrets(text: str) -> str:
    result = text
    for pattern in _SECRET_PATTERNS:
        if pattern.pattern.startswith("-----BEGIN"):
            result = pattern.sub("[redacted private key]", result)
        else:
            result = pattern.sub("[redacted]", result)
    return result


def _clean_text(
    value: Any,
    limit: int,
    label: str,
    *,
    required: bool = False,
    keep_newlines: bool = False,
) -> str:
    if not isinstance(value, str):
        raise FieldModeError(f"{label} must be text")
    text = _strip_controls(value, keep_newlines=keep_newlines)
    if keep_newlines:
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
    else:
        text = re.sub(r"\s+", " ", text).strip()
    if required and not text:
        raise FieldModeError(f"{label} cannot be empty")
    if len(text) > limit:
        raise FieldModeError(
            f"{label} is too long (maximum {limit} characters)"
        )
    return text


def _clean_message(value: Any, limit: int = MAX_MESSAGE_CHARS) -> str:
    text = "" if value is None else str(value)
    text = _strip_controls(text)
    text = re.sub(r"\s+", " ", text).strip()
    text = _redact_secrets(text)
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "..."
    return text


def _normalize_key(value: Any, label: str = "id") -> str:
    text = _clean_text(value, MAX_ID_CHARS, label, required=True)
    text = re.sub(r"\s+", "_", text.casefold()).replace("-", "_")
    if not re.fullmatch(r"[a-z0-9_]+", text):
        raise FieldModeError(f"{label} has an invalid value")
    return text


# ---------------------------------------------------------------------------
# Curated emergency cards
# ---------------------------------------------------------------------------

def _card(
    ident: str,
    title: str,
    intro: str,
    call_first: str,
    steps: Sequence[str],
    do_not: Sequence[str],
) -> Dict[str, Any]:
    return {
        "id": ident,
        "title": title,
        "intro": intro,
        "call_first": call_first,
        "steps": list(steps),
        "do_not": list(do_not),
        "disclaimer": CARD_DISCLAIMER,
        "reviewed_at": FIELD_REVIEWED_AT,
        "review_max_age_days": FIELD_REVIEW_MAX_AGE_DAYS,
    }


_EMERGENCY_CARDS: Tuple[Dict[str, Any], ...] = (
    _card(
        "first_aid",
        "First aid",
        "General guidance for the first minutes. Keep yourself safe and call for help early.",
        FIRST_AID_CALL_FIRST,
        (
            "Check that the scene is safe for you. Do not become a second victim.",
            "Call local emergency services. Put the phone on speaker and follow their instructions.",
            "Check if the person responds and breathes normally.",
            "If they do not respond and do not breathe normally, start chest compressions as trained. Push hard and fast in the center of the chest. Let the dispatcher guide you.",
            "For heavy bleeding, press hard on the wound with a clean cloth or dressing. Keep pressing until help arrives.",
            "For choking, give back blows and abdominal thrusts if you are trained. Stop if the person breathes or becomes unresponsive.",
            "Keep the person warm and still. Do not give food or drink if they are drowsy or badly hurt.",
            "Stop and get expert help if you are unsure or the person gets worse.",
        ),
        (
            "Do not move a person with a suspected neck or back injury unless they are in immediate danger.",
            "Do not touch blood, vomit or body fluids without gloves or a barrier.",
            "Do not give medicine unless a doctor or poison service tells you to.",
        ),
    ),
    _card(
        "water",
        "Water",
        "Safe steps for drinking water when you are not sure it is clean.",
        "This is general guidance, not a lab test or a promise of safety. Follow local public-health advice.",
        (
            "Use the safest source you have. Sealed bottled water is best.",
            "If water looks cloudy, let it settle. Pour the clear water through a clean cloth.",
            "Bring clear water to a rolling boil for at least 1 minute. Let it cool before you drink. Boil longer at high altitude or as local health staff advise.",
            "If you cannot boil, use a water filter made for germs. Follow its instructions exactly. Most filters do not remove chemicals or viruses.",
            "If local health staff say to use a disinfectant, follow the label. Do not mix chemicals.",
            "Store treated water in a clean, covered container. Label it so people know it is treated.",
            "Use treated water for drinking, cooking, brushing teeth and washing food.",
        ),
        (
            "Do not drink untreated surface water, flood water, or water with fuel or a chemical color or smell.",
            "Do not mix bleach or other chemicals, and do not use scented or additive cleaners for water.",
            "Do not trust a clear look or a good smell as proof that water is safe.",
        ),
    ),
    _card(
        "fire",
        "Fire",
        "Protect people first. Leave if the fire is not small and easy to control.",
        "Call local emergency services first if a fire is not out, grows, or smoke fills a room. If you must leave, leave now.",
        (
            "Get everyone out first. Stay low under smoke if you must move.",
            "Close doors behind you when you leave. Go to your meeting place and count heads.",
            "Only try to put out a small fire if you are safe and have the right extinguisher. Pull the pin, aim at the base, squeeze and sweep.",
            "For a small oil pan fire, turn off the heat if it is safe. Cover the pan with a metal lid or fire blanket. Do not move the pan.",
            "For a generator, battery, solar or electrical fire, get away and call for help. Do not use water.",
            "Stop if the fire grows, smoke spreads, or you have no safe way out. Leave and call for help.",
            "Do not go back inside until emergency staff say it is safe.",
        ),
        (
            "Do not use water on electrical, oil or grease fires.",
            "Do not open a hot door. Feel it first with the back of your hand. If it is hot, use another way out.",
            "Do not go back inside for pets or things.",
        ),
    ),
    _card(
        "power",
        "Power",
        "Safety for power, generators and batteries. Treat electricity as lethal.",
        "Call local emergency services first for a shock, smoke, fire or a hurt person. Do not touch a person who may still be in contact with power.",
        (
            "Unplug the cord or switch off the power at a safe point before you touch a device. Do not open an electrical panel.",
            "Keep the area dry. Wear shoes with dry soles and do not stand in water.",
            "Keep generators outside, far from doors, windows and vents. Carbon monoxide can kill.",
            "Never connect a generator to house wiring without a proper transfer switch or approved interlock. Backfeeding can kill utility workers.",
            "Do not reset a breaker more than once. If it trips again, keep it off and find the fault.",
            "If a battery swells, gets hot, smells bad or smokes, move away and call emergency services. Do not touch it with bare hands.",
            "Stop if you see sparks, smoke, scorch marks or smell burning. Leave the area and call for help.",
        ),
        (
            "Do not work on live mains wiring or open a service panel. Use a qualified electrician.",
            "Do not use water on a live electrical fire.",
            "Do not use damaged cords, cracked plugs or a generator indoors.",
        ),
    ),
)

_CARD_IDS: Tuple[str, ...] = tuple(card["id"] for card in _EMERGENCY_CARDS)
CARD_IDS = _CARD_IDS


def _ensure_card_text_bounds() -> None:
    for card in _EMERGENCY_CARDS:
        chunks = [card["title"], card["intro"], card["call_first"], *card["steps"], *card["do_not"]]
        for chunk in chunks:
            if not chunk or len(chunk) > MAX_SPEECH_CHARS:
                raise RuntimeError("field-mode card text exceeds its bound")
            if any(ord(ch) < 32 or ord(ch) == 127 for ch in chunk):
                raise RuntimeError("field-mode card text contains a control character")


_ensure_card_text_bounds()


def emergency_cards() -> List[Dict[str, Any]]:
    """Return a copy of all curated emergency cards."""
    return copy.deepcopy(list(_EMERGENCY_CARDS))


def get_emergency_card(card_id: Any) -> Dict[str, Any]:
    """Return one card by id or alias, or raise FieldModeError."""
    key = _normalize_key(card_id, "card id")
    aliases = {
        "firstaid": "first_aid",
        "aid": "first_aid",
        "medical": "first_aid",
        "drinking_water": "water",
        "power_electric": "power",
        "electrical": "power",
        "energy": "power",
    }
    key = aliases.get(key, key)
    for card in _EMERGENCY_CARDS:
        if card["id"] == key:
            return copy.deepcopy(card)
    raise FieldModeError(
        "unknown card id; choose one of: " + ", ".join(_CARD_IDS)
    )


def card_plain_text(card_id: Any) -> str:
    """Return a printable, copyable plain-text version of one card."""
    card = get_emergency_card(card_id)
    lines = [card["title"].upper(), "=" * len(card["title"]), ""]
    lines.append(card["intro"])
    lines.append("")
    lines.append("CALL FIRST: " + card["call_first"])
    lines.append("")
    lines.append("Steps:")
    for number, step in enumerate(card["steps"], 1):
        lines.append(f"{number}. {step}")
    lines.append("")
    lines.append("Do not:")
    for item in card["do_not"]:
        lines.append("- " + item)
    lines.append("")
    lines.append(card["disclaimer"])
    text = "\n".join(lines).strip() + "\n"
    if len(text) > MAX_PLAIN_TEXT_CHARS:
        raise FieldModeError("the printable card text is too long")
    return _strip_controls(text, keep_newlines=True)


def all_cards_plain_text() -> str:
    """Return all emergency cards as one printable plain-text document."""
    parts = [card_plain_text(card["id"]) for card in _EMERGENCY_CARDS]
    text = ("\n" + ("-" * 70) + "\n\n").join(parts).strip() + "\n"
    if len(text) > MAX_PLAIN_TEXT_CHARS:
        raise FieldModeError("the printable field guide is too long")
    return text


# ---------------------------------------------------------------------------
# Field checklists and links
# ---------------------------------------------------------------------------

def _link(section: str, target: str, label: str) -> Dict[str, str]:
    return {"section": section, "target": target, "label": label}


_FIELD_CHECKLISTS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "before_work",
        "title": "Before field work",
        "summary": "A short check before outdoor or repair work.",
        "steps": [
            "Tell someone where you are going and when you will return.",
            "Check the weather, daylight and your exit route.",
            "Pack water, food, a light, a first-aid kit and a way to call for help.",
            "Wear gloves, eye protection and safe shoes for the task.",
            "Keep a fire extinguisher or water and a plan for any flame.",
        ],
        "stop_conditions": [
            "Do not start if a storm, flood, fire or unsafe structure blocks your route.",
            "Stop and call for help if someone is hurt or in danger.",
        ],
        "links": [
            _link("learn", "survival-priorities", "Open the survival priorities lesson"),
            _link("library", "disaster", "Open the post-disaster library"),
        ],
    },
    {
        "id": "water",
        "title": "Make water safe",
        "summary": "Check clean water before you drink or cook.",
        "steps": [
            "Choose the cleanest source. Sealed bottled water is safest.",
            "Let cloudy water settle. Pour it through a clean cloth.",
            "Boil clear water for at least 1 minute. Let it cool before you drink.",
            "If you cannot boil, use a filter made for germs and follow its instructions.",
            "Store treated water in a clean, covered container. Label it.",
        ],
        "stop_conditions": [
            "Do not drink water with fuel, chemical color or smell.",
            "Stop if you cannot boil or treat the water. Ask local health staff for help.",
        ],
        "links": [
            _link("learn", "water-purification", "Open the safe drinking water lesson"),
            _link("library", "water", "Open the water treatment library"),
        ],
    },
    {
        "id": "fire",
        "title": "Use fire safely",
        "summary": "Check the area before you light any flame.",
        "steps": [
            "Check local fire rules and bans before you light anything.",
            "Clear dry grass, paper, fuel and overhangs away from the fire area.",
            "Keep water, sand or the right extinguisher nearby.",
            "Watch children, pets and wind.",
            "Put the fire fully out before you leave.",
        ],
        "stop_conditions": [
            "Stop if the wind rises, smoke spreads or the fire grows out of the ring.",
            "Never use water on an electrical or oil fire. Leave and call emergency services.",
        ],
        "links": [
            _link("learn", "fire-safety", "Open the fire safety lesson"),
            _link("library", "disaster", "Open the post-disaster library"),
        ],
    },
    {
        "id": "first_aid",
        "title": "Prepare first aid",
        "summary": "Get ready before someone is hurt.",
        "steps": [
            "Save local emergency numbers and your location on paper.",
            "Check the first-aid kit and replace missing items.",
            "Put on gloves before you help with blood.",
            "Check the scene first so you do not become a second victim.",
            "Call emergency services for severe injury, trouble breathing or heavy bleeding.",
        ],
        "stop_conditions": [
            "Stop and call emergency services if the person is not breathing, bleeding heavily or becomes less alert.",
            "Follow dispatcher and medical advice. This is not medical diagnosis.",
        ],
        "links": [
            _link("learn", "first-aid-basics", "Open the first aid lesson"),
            _link("library", "medicine", "Open the medicine library"),
            _link("library", "medicine-wiki", "Open the medicine reference"),
        ],
    },
    {
        "id": "power",
        "title": "Power and generator check",
        "summary": "Check power and battery safety before you use it.",
        "steps": [
            "Keep generators outside, far from doors, windows and vents.",
            "Use a proper transfer switch or approved interlock for house wiring.",
            "Check cords, plugs and battery cases for damage before use.",
            "Keep the work area dry. Turn off and disconnect the source before you touch a part.",
            "Install a working carbon monoxide alarm where people sleep.",
        ],
        "stop_conditions": [
            "Stop if you see sparks, smoke, scorch marks, swollen batteries or smell burning.",
            "Do not work on live mains wiring. Call a qualified electrician.",
            "Never connect a generator to house wiring without a transfer switch.",
        ],
        "links": [
            _link("learn", "electrical-safety", "Open the electrical safety lesson"),
            _link("learn", "energy-battery-basics", "Open the battery basics lesson"),
            _link("library", "appropedia", "Open the practical sustainability library"),
        ],
    },
    {
        "id": "cistern_disinfection",
        "title": "Disinfect a cistern safely",
        "summary": "Use the CDC bleach dose only for treated water after official guidance, evacuation or a long absence.",
        "steps": [
            "Use this sheet only for a cistern that stores treated public water, after official guidance, evacuation or a long absence.",
            "Close the valves to filters, softeners and other water treatment units, or follow their maker's instructions.",
            "Wear non-porous gloves and eye protection. Open a window or door so fumes can escape.",
            "Check the label: use unscented liquid household bleach with 5%-9% sodium hypochlorite. Never mix bleach with ammonia or another cleaner.",
            "Add 3 cups of bleach per 100 gallons of water in the tank. Run each faucet until you smell chlorine.",
            "Wait at least 12 hours. Drain to a sanitary sewer, refill with clean safe water and flush every faucet.",
        ],
        "stop_conditions": [
            "Stop if you smell strong fumes, feel dizzy or cough. Move to fresh air and get help.",
            "Stop if bleach touches your skin or eyes. Rinse with water and call Poison Help or local emergency services for eye injury, breathing trouble or swallowing.",
            "Ask the local health department before draining or cleaning a cistern with untreated or unknown water, or if anyone may have drunk unsafe water.",
        ],
        "links": [
            _link("learn", "water-purification", "Open the safe drinking water lesson"),
            _link("library", "water", "Open the water treatment library"),
        ],
    },
    {
        "id": "battery_fire",
        "title": "Battery fire and swelling steps",
        "summary": "Do not touch a hot, swollen, hissing, smoking or leaking battery. Get everyone out and call for help.",
        "steps": [
            "Treat a pack that is hot, swollen, bulging, hissing, smoking, leaking or has a chemical odor as a battery failure emergency.",
            "Do not touch, move, squeeze, cover or try to cool the battery.",
            "Do not use water on an electrical or battery fire.",
            "Get everyone away from the pack. Close the door if you can do so safely.",
            "Call local emergency services from a safe place.",
            "For a damaged or swollen battery that is not hot, smoking or hissing, stop using it, keep it away from flammable items and take it to a battery recycler or hazardous waste site.",
        ],
        "stop_conditions": [
            "If a battery is hot, swollen, hissing, smoking, leaking or burning, get everyone out and call local emergency services. Do not re-enter or move the battery.",
            "If you feel dizzy, confused or short of breath, get fresh air and call emergency services.",
            "A normal temperature reading does not prove a battery is safe.",
        ],
        "links": [
            _link("learn", "energy-battery-basics", "Open the battery basics lesson"),
            _link("learn", "electrical-safety", "Open the electrical safety lesson"),
            _link("library", "appropedia", "Open the practical sustainability library"),
        ],
    },
    {
        "id": "road_stop_lines",
        "title": "Road and trail stop lines",
        "summary": "Report from a safe place. Never enter flood water, pass barricades or go near downed lines.",
        "steps": [
            "Park or stand well off the road and away from water, debris and power lines before you make a report.",
            "Turn around for water flowing over the road. Never enter flood water on foot or in a vehicle.",
            "Treat every downed or low power line as energized. Stay far away and keep others back.",
            "Do not drive around barricades or road closure signs.",
            "Report the location, condition, your confidence and when you saw it. A stale or low-confidence report only asks you to check with local officials.",
            "Check official weather and road notices when you can.",
        ],
        "stop_conditions": [
            "Call local emergency services for a crash, injury, someone trapped, a downed power line, fire or fast-moving flood water.",
            "Do not stop in a traffic lane.",
            "If you are unsure whether a route is safe, do not travel it.",
        ],
        "links": [
            _link("learn", "survival-priorities", "Open the survival priorities lesson"),
            _link("library", "disaster", "Open the post-disaster library"),
        ],
    },
    {
        "id": "night_power",
        "title": "Night power steps",
        "summary": "Plan which loads to keep at night. Never switch hardware from OffGrid and never silence alarms.",
        "steps": [
            "List each load with its watts, hours and priority: critical, comfort or deferrable.",
            "Keep medical, communication, smoke, carbon monoxide and other alarm loads in the plan at all times.",
            "Set a night window and an owner watt budget. Save the plan only with explicit consent. OffGrid switches nothing.",
            "Check the plan for the night window. Critical loads stay even when they exceed the budget; add power or reduce other loads.",
            "Dim lights or switch off comfort and deferrable loads by hand, one at a time.",
            "Confirm alarms still work before you sleep. Use the device maker or a clinician to confirm any medical backup plan.",
        ],
        "stop_conditions": [
            "Stop and use a different plan if critical loads exceed the night budget. Do not unplug medical or alarm equipment to make the budget fit.",
            "Never silence smoke, carbon monoxide or medical alarms.",
            "If smoke, sparks, a burning smell or a hot battery appears, use the fire and battery stop lines and call local emergency services.",
        ],
        "links": [
            _link("learn", "electrical-safety", "Open the electrical safety lesson"),
            _link("learn", "energy-battery-basics", "Open the battery basics lesson"),
            _link("library", "appropedia", "Open the practical sustainability library"),
        ],
    },
    {
        "id": "drone_repeater_flight",
        "title": "Drone repeater flight and Part 107 quick list",
        "summary": "Plan a simulated repeater drop with launch, release, check-in and retrieval steps, stop lines and a Part 107 quick list. OffGrid never flies or releases anything.",
        "steps": [
            "Before launch: record a site survey and a clear drop zone in drone-repeater, check the plan, limits, measured wind and gust, airspace, people and drop zone, payload and mount security, battery level and failsafe, and record all seven named checks in launch-confirm.",
            "Launch only with a fresh human confirmation, within the plan wind and gust limits, with a working non-GPS fallback, and with the drone in visual line of sight. Do not launch if wind, gust, battery or airspace is not clear.",
            "Confirm the release area is clear: no people or animals below, no power lines, roads or water under the drop, the clear drop radius is big enough, and the owner or landowner gave permission. Do not drop the node where it creates an undue hazard.",
            "Release the simulated node only over the recorded clear drop zone. In real flight, secure the node, mount and release hardware and check all-up weight before takeoff.",
            "After release, record a mesh check-in. Note the last-heard time; a missed check-in does not prove the node failed, so check the site or plan a retrieval flight.",
            "Retrieval: record a new launch confirmation before the second simulated flight, pick up the node, return to launch and resolve any retrieval marker only after a person confirms recovery.",
            "Part 107 quick list: work, business or community-network use needs a Part 107 remote pilot certificate even when the drone is under 250 g. Register every Part 107 drone and mark the number, comply with Remote ID, and take and carry TRUST for pure recreational flight.",
            "Part 107 limits: stay at or below 400 ft above ground level in Class G airspace (structure exception or waiver for higher), get FAA authorization in controlled airspace, keep visual line of sight, fly at 100 mph groundspeed or less, keep 3 statute miles visibility and cloud clearance, follow operations-over-people rules, use night anti-collision lighting, and keep under 55 lb.",
        ],
        "stop_conditions": [
            "Stop for any injury, rotor strike, fire, smoke, swelling battery, lost aircraft, aircraft near another aircraft, or people or animals in the drop zone. Keep people away and call local emergency services.",
            "Do not launch if wind, gust, battery, link, GPS/fallback navigation, airspace or landowner permission is not clear. Never rely on GPS alone and never fly over people without compliant aircraft or a waiver.",
            "This checklist is general field guidance, not legal advice, flight approval or FAA authorization. If you are unsure, do not fly; check current FAA sources, weather and local rules and get expert help.",
        ],
        "links": [
            _link("learn", "electrical-safety", "Open the electrical safety lesson"),
            _link("learn", "survival-priorities", "Open the survival priorities lesson"),
            _link("library", "disaster", "Open the post-disaster library"),
        ],
    },
)

_CHECKLIST_IDS: Tuple[str, ...] = tuple(item["id"] for item in _FIELD_CHECKLISTS)
CHECKLIST_IDS = _CHECKLIST_IDS


def saved_guide_links(root: Any) -> List[Dict[str, str]]:
    """Return metadata-only links for saved OffGrid guides, or an empty list."""
    if root is None:
        return []
    try:
        from .guide import list_guides

        rows = list_guides(Path(root))
    except Exception:
        return []
    links: List[Dict[str, str]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        title = _clean_message(row.get("title") or "Saved guide", 120) or "Saved guide"
        path = _clean_message(row.get("path") or "", 300)
        if not path:
            continue
        links.append(_link("guides", path, title))
    return links


def field_checklists(root: Any = None) -> List[Dict[str, Any]]:
    """Return field checklists with learning, library and saved-guide links."""
    saved = saved_guide_links(root)
    result: List[Dict[str, Any]] = []
    for item in _FIELD_CHECKLISTS:
        copied = copy.deepcopy(item)
        copied["saved_guides"] = copy.deepcopy(saved)
        copied["reviewed_at"] = FIELD_REVIEWED_AT
        copied["review_max_age_days"] = FIELD_REVIEW_MAX_AGE_DAYS
        result.append(copied)
    return result


def _curated_checklist(checklist_id: Any) -> Dict[str, Any]:
    key = _normalize_key(checklist_id, "checklist id")
    for item in _FIELD_CHECKLISTS:
        if item["id"] == key:
            return item
    raise FieldModeError(
        "unknown checklist id; choose one of: " + ", ".join(_CHECKLIST_IDS)
    )


def get_field_checklist(checklist_id: Any, root: Any = None) -> Dict[str, Any]:
    key = _normalize_key(checklist_id, "checklist id")
    for item in field_checklists(root):
        if item["id"] == key:
            return item
    raise FieldModeError(
        "unknown checklist id; choose one of: " + ", ".join(_CHECKLIST_IDS)
    )


def checklist_plain_text(checklist_id: Any) -> str:
    # Plain checklist text never lists saved guides, so read the curated row
    # directly. This avoids a guide-folder scan for every checklist in a
    # packet or phone snapshot.
    item = _curated_checklist(checklist_id)
    lines = [item["title"].upper(), "=" * len(item["title"]), "", item["summary"], ""]
    lines.append("Checks:")
    for number, step in enumerate(item["steps"], 1):
        lines.append(f"{number}. {step}")
    lines.append("")
    lines.append("Stop conditions:")
    for note in item["stop_conditions"]:
        lines.append("- " + note)
    lines.append("")
    lines.append(CARD_DISCLAIMER)
    text = "\n".join(lines).strip() + "\n"
    if len(text) > MAX_PLAIN_TEXT_CHARS:
        raise FieldModeError("the printable checklist text is too long")
    return _strip_controls(text, keep_newlines=True)


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------

def field_content_freshness(
    clock: Any = None, reviewed_at: Any = None
) -> Dict[str, Any]:
    """Describe how old the field guidance is, using a safe clock."""
    try:
        seconds = float(clock()) if callable(clock) else time.time()
    except Exception:  # noqa: BLE001 - an odd clock must not break field mode
        seconds = time.time()
    reviewed_text = FIELD_REVIEWED_AT
    if isinstance(reviewed_at, str) and len(reviewed_at) == 10:
        try:
            datetime.strptime(reviewed_at, "%Y-%m-%d")
            if reviewed_at > reviewed_text:
                reviewed_text = reviewed_at
        except ValueError:
            pass
    try:
        reviewed = datetime.strptime(reviewed_text, "%Y-%m-%d").replace(
            tzinfo=timezone.utc
        )
        reviewed_seconds = reviewed.timestamp()
        age_days = max(0, int((seconds - reviewed_seconds) // 86400))
        due_seconds = reviewed_seconds + FIELD_REVIEW_MAX_AGE_DAYS * 86400
        due_at = datetime.fromtimestamp(due_seconds, timezone.utc).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        age_days = 0
        due_at = ""
    stale = age_days > FIELD_REVIEW_MAX_AGE_DAYS
    due_soon = not stale and age_days >= FIELD_REVIEW_MAX_AGE_DAYS - 30
    status = "stale" if stale else ("due_soon" if due_soon else "current")
    if stale:
        message = (
            f"Field guidance was last reviewed on {reviewed_text} "
            f"({age_days} days ago). Check local advice before you rely on it."
        )
    elif due_soon:
        message = (
            f"Field guidance was last reviewed on {reviewed_text} "
            f"({age_days} days ago). A review is due by {due_at}."
        )
    else:
        message = (
            f"Field guidance was last reviewed on {reviewed_text} "
            f"({age_days} days ago)."
        )
    return {
        "reviewed_at": reviewed_text,
        "static_reviewed_at": FIELD_REVIEWED_AT,
        "review_max_age_days": FIELD_REVIEW_MAX_AGE_DAYS,
        "review_due_at": due_at,
        "age_days": age_days,
        "stale": stale,
        "due_soon": due_soon,
        "status": status,
        "message": message,
    }


def field_mode_overview(
    root: Any = None, speech: Any = None, clock: Any = None
) -> Dict[str, Any]:
    """Return card and checklist summaries for the Control Center page."""
    reviewed_at = effective_field_reviewed_at(root)
    checklists = []
    for item in field_checklists(root):
        checklists.append(
            {
                "id": item["id"],
                "title": item["title"],
                "summary": item["summary"],
                "step_count": len(item["steps"]),
                "links": copy.deepcopy(item["links"]),
                "saved_guides": copy.deepcopy(item["saved_guides"]),
                "reviewed_at": reviewed_at,
                "review_max_age_days": item.get("review_max_age_days"),
            }
        )
    cards = []
    for card in _EMERGENCY_CARDS:
        cards.append(
            {
                "id": card["id"],
                "title": card["title"],
                "intro": card["intro"],
                "step_count": len(card["steps"]),
                "do_not_count": len(card["do_not"]),
                "reviewed_at": reviewed_at,
                "review_max_age_days": card.get("review_max_age_days"),
            }
        )
    speech_status: Any = None
    if speech is not None:
        status = getattr(speech, "status", None)
        if callable(status):
            speech_status = status()
    return {
        "title": "Field mode",
        "disclaimer": CARD_DISCLAIMER,
        "cards": cards,
        "checklists": checklists,
        "voice_commands": [dict(item) for item in VOICE_COMMANDS],
        "low_power": {
            "pause_battery_percent": LOW_BATTERY_PAUSE_PERCENT,
            "resume_battery_percent": LOW_BATTERY_RESUME_PERCENT,
            "pause_temperature_c": HIGH_TEMPERATURE_PAUSE_C,
            "resume_temperature_c": HIGH_TEMPERATURE_RESUME_C,
        },
        "speech": speech_status,
        "freshness": field_content_freshness(clock, reviewed_at),
    }


# ---------------------------------------------------------------------------
# Local speech
# ---------------------------------------------------------------------------

class FieldSpeech:
    """Speak short text with a local engine, or report it as unavailable.

    ``health`` and ``synthesize`` are injectable for tests.  The synthesize
    callable receives ``(text, out_path=out_path)`` and returns WAV bytes.
    The default path uses :mod:`offgrid.local_tts` and never calls a cloud
    service.
    """

    def __init__(
        self,
        *,
        health: Optional[Callable[[], Any]] = None,
        synthesize: Optional[Callable[..., Any]] = None,
        max_chars: int = MAX_SPEECH_CHARS,
        mock: bool = False,
    ) -> None:
        self._health = health
        self._synthesize = synthesize
        self.max_chars = max(1, min(int(max_chars), local_tts.MAX_TTS_INPUT_CHARS))
        self.mock = bool(mock)

    def status(self) -> Dict[str, Any]:
        try:
            checker = self._health
            if checker is None:
                checker = lambda: local_tts.tts_health(mock=self.mock)
            result = checker()
        except Exception as exc:  # noqa: BLE001 - speech is optional
            detail = _clean_message(f"local speech is unavailable: {exc}")
            return {
                "ok": False,
                "available": False,
                "backend": "unconfigured",
                "detail": detail or "local speech is unavailable",
            }
        if not isinstance(result, dict):
            return {
                "ok": False,
                "available": False,
                "backend": "unconfigured",
                "detail": "local speech health check returned an invalid result",
            }
        ok = bool(result.get("ok"))
        backend = _clean_message(result.get("backend") or ("local" if ok else "unconfigured"), 40)
        detail = _clean_message(
            result.get("detail")
            or ("local speech is ready" if ok else "local speech is not configured")
        )
        return {
            "ok": ok,
            "available": ok,
            "backend": backend or ("local" if ok else "unconfigured"),
            "detail": detail or ("local speech is ready" if ok else "local speech is not configured"),
        }

    def _unavailable(self, detail: str, *, spoken: str = "", backend: str = "unconfigured") -> Dict[str, Any]:
        message = _clean_message(detail) or "local speech is unavailable"
        return {
            "ok": False,
            "available": False,
            "spoken": spoken,
            "backend": backend,
            "detail": message,
            "reason": message,
            "audio": b"",
            "bytes": 0,
            "path": "",
            "mime": "audio/wav",
        }

    def speak(self, text: Any, out_path: Any = None) -> Dict[str, Any]:
        spoken = _clean_text(
            text,
            self.max_chars,
            "speech text",
            required=True,
            keep_newlines=True,
        )
        spoken = _redact_secrets(spoken)
        spoken = re.sub(r"\s+", " ", spoken).strip()
        if not spoken:
            raise FieldModeError("speech text cannot be empty")
        status = self.status()
        if not status.get("ok"):
            return self._unavailable(
                str(status.get("detail") or "local speech is not configured"),
                spoken=spoken,
                backend=str(status.get("backend") or "unconfigured"),
            )
        try:
            if self._synthesize is not None:
                data = self._synthesize(spoken, out_path=out_path)
            else:
                data = local_tts.synthesize_wav(
                    spoken, out_path=out_path, mock=self.mock
                )
        except local_tts.LocalTTSError as exc:
            return self._unavailable(
                f"local speech failed: {exc}",
                spoken=spoken,
                backend=str(status.get("backend") or "unconfigured"),
            )
        except Exception as exc:  # noqa: BLE001 - never fake speech
            return self._unavailable(
                f"local speech failed: {exc}",
                spoken=spoken,
                backend=str(status.get("backend") or "unconfigured"),
            )
        if not isinstance(data, (bytes, bytearray)) or not data:
            return self._unavailable(
                "local speech returned no audio",
                spoken=spoken,
                backend=str(status.get("backend") or "unconfigured"),
            )
        audio = bytes(data)
        if len(audio) > MAX_AUDIO_BYTES:
            return self._unavailable(
                "local speech audio is too large",
                spoken=spoken,
                backend=str(status.get("backend") or "unconfigured"),
            )
        path_text = ""
        if out_path is not None:
            try:
                if Path(out_path).is_file():
                    path_text = str(Path(out_path))
            except OSError:
                path_text = ""
        return {
            "ok": True,
            "available": True,
            "spoken": spoken,
            "backend": str(status.get("backend") or "local"),
            "detail": str(status.get("detail") or "local speech is ready"),
            "audio": audio,
            "bytes": len(audio),
            "path": path_text,
            "mime": "audio/wav",
        }


def speak_text(
    text: Any,
    out_path: Any = None,
    *,
    speech: Optional[FieldSpeech] = None,
    health: Optional[Callable[[], Any]] = None,
    synthesize: Optional[Callable[..., Any]] = None,
    mock: bool = False,
) -> Dict[str, Any]:
    """Speak one short text locally, or return a clear unavailable result."""
    engine = speech or FieldSpeech(health=health, synthesize=synthesize, mock=mock)
    return engine.speak(text, out_path=out_path)


# ---------------------------------------------------------------------------
# Low-battery and high-temperature rule
# ---------------------------------------------------------------------------

def _bounded_number(
    value: Any,
    label: str,
    minimum: float,
    maximum: float,
    *,
    allow_none: bool,
) -> Optional[float]:
    if value is None:
        if allow_none:
            return None
        raise FieldModeError(f"{label} is required")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FieldModeError(f"{label} must be a number")
    number = float(value)
    if not math.isfinite(number) or number < minimum or number > maximum:
        raise FieldModeError(
            f"{label} must be between {minimum:g} and {maximum:g}"
        )
    return number


def heavy_job_decision(
    battery_percent: Any = None,
    temperature_c: Any = None,
    *,
    charging: Optional[bool] = None,
    previously_paused: bool = False,
    pause_causes: Any = None,
    low_battery_percent: Any = LOW_BATTERY_PAUSE_PERCENT,
    resume_battery_percent: Any = LOW_BATTERY_RESUME_PERCENT,
    high_temperature_c: Any = HIGH_TEMPERATURE_PAUSE_C,
    resume_temperature_c: Any = HIGH_TEMPERATURE_RESUME_C,
) -> Dict[str, Any]:
    """Decide if heavy model jobs should pause or resume.

    Battery pauses at or below 20% unless charging, and high temperature
    pauses at or above 40 C.  A job that is already paused waits for 30% or
    cooler than 35 C, which stops rapid on/off cycling.  Missing readings do
    not cause a new pause; if a paused job loses both readings, it stays
    paused until data returns.
    """
    if charging is not None and not isinstance(charging, bool):
        raise FieldModeError("charging must be true, false, or empty")
    if not isinstance(previously_paused, bool):
        raise FieldModeError("previously_paused must be true or false")
    if pause_causes is None:
        prior_causes: Tuple[str, ...] = ()
    elif isinstance(pause_causes, (list, tuple, set)):
        cleaned_causes: List[str] = []
        for item in pause_causes:
            if not isinstance(item, str) or item not in ("battery", "temperature"):
                raise FieldModeError("pause_causes must contain battery or temperature")
            if item not in cleaned_causes:
                cleaned_causes.append(item)
        prior_causes = tuple(cleaned_causes)
    else:
        raise FieldModeError("pause_causes must be a list of causes")
    battery = _bounded_number(
        battery_percent, "battery_percent", 0.0, 100.0, allow_none=True
    )
    temperature = _bounded_number(
        temperature_c, "temperature_c", -50.0, 100.0, allow_none=True
    )
    low = _bounded_number(
        low_battery_percent, "low_battery_percent", 0.0, 100.0, allow_none=False
    )
    resume_low = _bounded_number(
        resume_battery_percent,
        "resume_battery_percent",
        0.0,
        100.0,
        allow_none=False,
    )
    high = _bounded_number(
        high_temperature_c,
        "high_temperature_c",
        0.0,
        100.0,
        allow_none=False,
    )
    resume_high = _bounded_number(
        resume_temperature_c,
        "resume_temperature_c",
        0.0,
        100.0,
        allow_none=False,
    )
    assert low is not None and resume_low is not None
    assert high is not None and resume_high is not None
    if resume_low < low:
        raise FieldModeError(
            "resume_battery_percent must be at least low_battery_percent"
        )
    if resume_high > high:
        raise FieldModeError(
            "resume_temperature_c must be at most high_temperature_c"
        )

    reasons: List[str] = []
    active_causes: List[str] = []
    if previously_paused:
        if battery is not None and charging is not True and battery < resume_low:
            reasons.append(
                f"battery is {battery:g}%, below the {resume_low:g}% resume level"
            )
            active_causes.append("battery")
        if temperature is not None and temperature > resume_high:
            reasons.append(
                f"temperature is {temperature:g} C, above the {resume_high:g} C resume level"
            )
            active_causes.append("temperature")
        if "battery" in prior_causes and battery is None:
            reasons.append("battery reading is missing while paused for battery")
            active_causes.append("battery")
        if "temperature" in prior_causes and temperature is None:
            reasons.append("temperature reading is missing while paused for temperature")
            active_causes.append("temperature")
        if not reasons and battery is None and temperature is None:
            reasons.append("battery and temperature readings are missing")
            active_causes.extend(["battery", "temperature"])
        pause = bool(reasons)
        action = "hold_pause" if pause else "resume"
    else:
        if battery is not None and charging is not True and battery <= low:
            reasons.append(
                f"battery is {battery:g}%, at or below the {low:g}% pause level"
            )
            active_causes.append("battery")
        if temperature is not None and temperature >= high:
            reasons.append(
                f"temperature is {temperature:g} C, at or above the {high:g} C pause level"
            )
            active_causes.append("temperature")
        pause = bool(reasons)
        action = "pause" if pause else "ok"

    return {
        "pause": pause,
        "action": action,
        "reasons": reasons,
        "pause_causes": active_causes,
        "battery_percent": battery,
        "temperature_c": temperature,
        "charging": charging,
        "previously_paused": previously_paused,
        "thresholds": {
            "low_battery_percent": low,
            "resume_battery_percent": resume_low,
            "high_temperature_c": high,
            "resume_temperature_c": resume_high,
        },
    }


def should_pause_heavy_jobs(
    battery_percent: Any = None,
    temperature_c: Any = None,
    *,
    charging: Optional[bool] = None,
    previously_paused: bool = False,
    low_battery_percent: Any = LOW_BATTERY_PAUSE_PERCENT,
    resume_battery_percent: Any = LOW_BATTERY_RESUME_PERCENT,
    high_temperature_c: Any = HIGH_TEMPERATURE_PAUSE_C,
    resume_temperature_c: Any = HIGH_TEMPERATURE_RESUME_C,
) -> bool:
    """Return True when heavy model jobs should pause."""
    return bool(
        heavy_job_decision(
            battery_percent,
            temperature_c,
            charging=charging,
            previously_paused=previously_paused,
            low_battery_percent=low_battery_percent,
            resume_battery_percent=resume_battery_percent,
            high_temperature_c=high_temperature_c,
            resume_temperature_c=resume_temperature_c,
        )["pause"]
    )


# ---------------------------------------------------------------------------
# Voice commands and slide reader
# ---------------------------------------------------------------------------

def match_voice_command(text: Any) -> Dict[str, Any]:
    """Turn a spoken phrase into a small intent for the UI."""
    cleaned = _clean_text(text, MAX_VOICE_INPUT_CHARS, "voice command")
    raw = _redact_secrets(cleaned)
    if len(raw) > MAX_RAW_CHARS:
        raw = raw[: MAX_RAW_CHARS - 3].rstrip() + "..."
    if not cleaned:
        return {"intent": "unknown", "target": None, "known": False, "raw": ""}
    normalized = re.sub(r"[^a-z0-9\s-]+", " ", cleaned.casefold())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    for intent, pattern, target in _VOICE_RULES:
        if pattern.search(normalized):
            return {
                "intent": intent,
                "target": target,
                "known": True,
                "raw": raw,
            }
    return {"intent": "unknown", "target": None, "known": False, "raw": raw}


def _card_intro_text(card: Dict[str, Any]) -> str:
    text = " ".join(
        [
            card["title"] + ".",
            card["intro"],
            card["call_first"],
            card["disclaimer"],
        ]
    )
    return _clean_text(text, MAX_SPEECH_CHARS, "card text", required=True)


def _checklist_slides(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    slides: List[Dict[str, Any]] = []
    intro = _clean_text(
        f"{item['title']}. {item['summary']}",
        MAX_SPEECH_CHARS,
        "checklist text",
        required=True,
    )
    slides.append(
        {
            "kind": "checklist",
            "checklist_id": item["id"],
            "title": item["title"],
            "text": intro,
            "step": None,
            "steps": len(item["steps"]),
        }
    )
    total = len(item["steps"])
    for number, step in enumerate(item["steps"], 1):
        text = _clean_text(
            f"Step {number} of {total}. {step}",
            MAX_SPEECH_CHARS,
            "checklist step",
            required=True,
        )
        slides.append(
            {
                "kind": "checklist",
                "checklist_id": item["id"],
                "title": item["title"],
                "text": text,
                "step": number,
                "steps": total,
            }
        )
    for note in item["stop_conditions"]:
        text = _clean_text(
            f"Safety note. {note}",
            MAX_SPEECH_CHARS,
            "checklist safety note",
            required=True,
        )
        slides.append(
            {
                "kind": "checklist",
                "checklist_id": item["id"],
                "title": item["title"],
                "text": text,
                "step": None,
                "steps": total,
                "safety": True,
            }
        )
    return slides


def _card_slides(card: Dict[str, Any]) -> List[Dict[str, Any]]:
    slides: List[Dict[str, Any]] = [
        {
            "kind": "card",
            "card_id": card["id"],
            "title": card["title"],
            "text": _card_intro_text(card),
            "step": None,
            "steps": len(card["steps"]),
        }
    ]
    total = len(card["steps"])
    for number, step in enumerate(card["steps"], 1):
        text = _clean_text(
            f"Step {number} of {total}. {step}",
            MAX_SPEECH_CHARS,
            "card step",
            required=True,
        )
        slides.append(
            {
                "kind": "card",
                "card_id": card["id"],
                "title": card["title"],
                "text": text,
                "step": number,
                "steps": total,
            }
        )
    for note in card["do_not"]:
        text = _clean_text(
            f"Warning. {note}",
            MAX_SPEECH_CHARS,
            "card warning",
            required=True,
        )
        slides.append(
            {
                "kind": "card",
                "card_id": card["id"],
                "title": card["title"],
                "text": text,
                "step": None,
                "steps": total,
                "safety": True,
            }
        )
    return slides


def split_speech_text(text: Any, *, max_chars: int = MAX_SPEECH_CHARS) -> List[str]:
    """Split long text into short, redacted chunks for local speech."""
    cleaned = _clean_text(text, MAX_PLAIN_TEXT_CHARS, "speech text", required=True)
    cleaned = _redact_secrets(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        raise FieldModeError("speech text cannot be empty")
    try:
        limit = int(max_chars)
    except (TypeError, ValueError):
        limit = MAX_SPEECH_CHARS
    limit = max(1, min(limit, MAX_SPEECH_CHARS))
    if len(cleaned) <= limit:
        return [cleaned]
    chunks: List[str] = []
    current = ""

    def add_words(part: str) -> None:
        nonlocal current
        for word in part.split():
            while len(word) > limit:
                if current:
                    chunks.append(current)
                    current = ""
                chunks.append(word[:limit])
                word = word[limit:]
            if not word:
                continue
            candidate = f"{current} {word}".strip() if current else word
            if len(candidate) <= limit:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                current = word

    for sentence in re.split(r"(?<=[.!?;:])\s+", cleaned):
        if not sentence:
            continue
        candidate = f"{current} {sentence}".strip() if current else sentence
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(sentence) <= limit:
            current = sentence
        else:
            add_words(sentence)
    if current:
        chunks.append(current)
    return [chunk for chunk in chunks if chunk]


def card_speech_segments(card_id: Any) -> List[Dict[str, Any]]:
    """Return short read-aloud segments for one emergency card."""
    return _card_slides(get_emergency_card(card_id))


def checklist_speech_segments(checklist_id: Any, root: Any = None) -> List[Dict[str, Any]]:
    """Return short read-aloud segments for one field checklist."""
    return _checklist_slides(get_field_checklist(checklist_id, root))


def _build_slides(include_checklists: bool) -> List[Dict[str, Any]]:
    slides: List[Dict[str, Any]] = [
        {
            "kind": "overview",
            "title": "Field mode",
            "text": (
                "Offline field mode. Emergency cards: first aid, water, fire and power. "
                "Say a topic, or say next, previous, repeat or stop. "
                + CARD_DISCLAIMER
            ),
            "step": None,
            "steps": 1,
        }
    ]
    for card in _EMERGENCY_CARDS:
        slides.extend(_card_slides(card))
    if include_checklists:
        for item in _FIELD_CHECKLISTS:
            slides.extend(_checklist_slides(item))
    return slides


class FieldReader:
    """Read the field cards and checklists in order with simple navigation."""

    def __init__(self, *, include_checklists: bool = True) -> None:
        self._slides = _build_slides(bool(include_checklists))
        self._index = 0
        self._active = True

    @property
    def total(self) -> int:
        return len(self._slides)

    @property
    def index(self) -> int:
        return self._index

    @property
    def stopped(self) -> bool:
        return not self._active

    def _current_slide(self) -> Dict[str, Any]:
        slide = copy.deepcopy(self._slides[self._index])
        slide["index"] = self._index
        slide["total"] = len(self._slides)
        slide["active"] = self._active
        slide["stopped"] = self.stopped
        slide["text"] = _clean_message(slide.get("text") or "", MAX_SPEECH_CHARS)
        return slide

    def current(self) -> Dict[str, Any]:
        return self._current_slide()

    def _result(self, *, changed: bool, message: str = "") -> Dict[str, Any]:
        result = {
            "ok": True,
            "changed": changed,
            "index": self._index,
            "total": len(self._slides),
            "slide": self.current(),
            "stopped": self.stopped,
            "active": self._active,
        }
        if message:
            result["message"] = message
        return result

    def _first_index_for_card(self, card_id: str) -> Optional[int]:
        for index, slide in enumerate(self._slides):
            if slide.get("card_id") == card_id:
                return index
        return None

    def select_card(self, card_id: Any) -> Dict[str, Any]:
        key = _normalize_key(card_id, "card id")
        if key not in _CARD_IDS:
            raise FieldModeError(
                "unknown card id; choose one of: " + ", ".join(_CARD_IDS)
            )
        target = self._first_index_for_card(key)
        if target is None:
            raise FieldModeError(f"card {key!r} is not in this field guide")
        changed = target != self._index or not self._active
        self._index = target
        self._active = True
        return self._result(changed=changed, message=f"Opened {key.replace('_', ' ')}.")

    def go_next(self) -> Dict[str, Any]:
        changed = False
        if self._index < len(self._slides) - 1:
            self._index += 1
            changed = True
        if not self._active:
            self._active = True
            changed = True
        message = "" if self._index < len(self._slides) - 1 else "End of field guide."
        return self._result(changed=changed, message=message)

    def go_previous(self) -> Dict[str, Any]:
        changed = False
        if self._index > 0:
            self._index -= 1
            changed = True
        if not self._active:
            self._active = True
            changed = True
        return self._result(changed=changed)

    def repeat(self) -> Dict[str, Any]:
        changed = not self._active
        self._active = True
        result = self._result(changed=changed)
        result["repeated"] = True
        return result

    def stop(self) -> Dict[str, Any]:
        changed = self._active
        self._active = False
        return self._result(changed=changed, message="Stopped.")

    def handle_voice(self, text: Any) -> Dict[str, Any]:
        command = match_voice_command(text)
        intent = command["intent"]
        target = command["target"]
        handled = True
        extra: Dict[str, Any] = {}
        if intent == "stop":
            result = self.stop()
        elif intent == "next":
            result = self.go_next()
        elif intent == "previous":
            result = self.go_previous()
        elif intent == "repeat":
            result = self.repeat()
        elif intent in ("first_aid", "water", "fire", "power"):
            card_id = str(target or intent)
            first = self._first_index_for_card(card_id)
            if first is None:
                result = self._result(changed=False, message="Card is not in this field guide.")
                handled = False
            else:
                changed = first != self._index or not self._active
                self._index = first
                self._active = True
                result = self._result(
                    changed=changed,
                    message=f"Opened {card_id.replace('_', ' ')}.",
                )
        elif intent == "emergency":
            changed = self._index != 0 or not self._active
            self._index = 0
            self._active = True
            result = self._result(
                changed=changed,
                message="Emergency cards: first aid, water, fire and power.",
            )
        else:
            handled = False
            result = self._result(
                changed=False,
                message="No match. Say next, previous, repeat, stop, or a topic.",
            )
        result.update(command)
        result["ok"] = True
        result["handled"] = handled
        result["stopped"] = self.stopped
        result["active"] = self._active
        if extra:
            result.update(extra)
        return result


__all__ = [
    "CARD_DISCLAIMER",
    "CARD_IDS",
    "CHECKLIST_IDS",
    "FieldModeError",
    "FieldReader",
    "FieldSpeech",
    "HIGH_TEMPERATURE_PAUSE_C",
    "HIGH_TEMPERATURE_RESUME_C",
    "LOW_BATTERY_PAUSE_PERCENT",
    "LOW_BATTERY_RESUME_PERCENT",
    "MAX_SPEECH_CHARS",
    "MAX_VOICE_INPUT_CHARS",
    "VOICE_COMMANDS",
    "all_cards_plain_text",
    "card_plain_text",
    "card_speech_segments",
    "checklist_plain_text",
    "checklist_speech_segments",
    "FIELD_REVIEWED_AT",
    "FIELD_REVIEW_MAX_AGE_DAYS",
    "emergency_cards",
    "field_checklists",
    "field_content_freshness",
    "field_mode_overview",
    "get_emergency_card",
    "get_field_checklist",
    "heavy_job_decision",
    "match_voice_command",
    "saved_guide_links",
    "should_pause_heavy_jobs",
    "speak_text",
    "split_speech_text",
]
