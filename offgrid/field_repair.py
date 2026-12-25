"""Repair companion: guided, conservative repair plans that work offline.

A person describes a broken item (and may add a local photo for reference).
OffGrid picks a small, low-risk diagnosis tree, asks a few questions, and
prints a plan with stop-and-get-help lines, tools, parts and simple steps.

Rules that this module keeps:

* The scope is deliberately small: bicycles, wooden furniture, clothing,
  portable lamps and hand-tightened sink/faucet drips.  Anything else gets an
  honest "outside my safe scope" card instead of invented steps.
* Safety-critical signals (gas, carbon monoxide, mains electricity, lithium
  batteries, fuel systems, vehicle brakes, sealed refrigerant, structural work,
  medical devices, mold/asbestos/lead) always produce a stop-and-get-help card
  with no repair steps, no parts and no tools.
* Manual citations come only from manuals saved in the local Library.  When no
  saved manual matches, the plan says so.  Citations are never invented.
* A photo is saved as a reference only.  OffGrid does not analyze images and
  says so in the plan.
* Everything stays in this workspace.  No network, no account, no telemetry.
"""

from __future__ import annotations

import re
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .field_log import FieldLogError, record as log_record
from .field_recycling import (
    RULESET_ID,
    detect_hazard_ids,
    format_options,
    recycling_guidance,
    repair_options,
    source_records,
)
from .manuals import ManualError, Manuals
from .path_safety import is_link_like
from .private_state import (
    read_private_json,
    safe_state_path,
    utc_stamp,
    write_private_json,
)

STATE_DIRECTORY = ".offgrid/field"
SESSIONS_FILENAME = "repair-sessions.json"
SCHEMA_VERSION = 1
MAX_SESSIONS = 50
MAX_TEXT = 500
MAX_PHOTO_BYTES = 10 * 1024 * 1024
PHOTO_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
PHOTO_NOTE = (
    "The photo was saved as a reference only; OffGrid did not analyze the "
    "image. Diagnosis uses your description."
)
NO_MANUAL_NOTE = (
    "No saved manual matched this item. Follow your product manual for exact steps."
)


class RepairError(ValueError):
    """A repair request was not valid.  The message is safe to show."""


def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    if value is None:
        return ""
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text[:limit]


# ---------------------------------------------------------------------------
# safety screen
# ---------------------------------------------------------------------------
_SAFETY_RULES: Tuple[Tuple[str, re.Pattern, str, Tuple[str, ...]], ...] = (
    (
        "gas",
        re.compile(
            r"\b(?:gas\s+leak|smell(?:s|ing)?\s+(?:of\s+)?gas|gas\s+smell|"
            r"propane|natural\s+gas|lp\s+gas|gas\s+line|gas\s+stove|gas\s+water\s+heater|"
            r"gas\s+fireplace|rotten\s+egg\s+smell)\b",
            re.IGNORECASE,
        ),
        "Gas can explode or cause carbon monoxide poisoning.",
        (
            "Leave the building now. Do not flip switches, light anything, or use a phone inside.",
            "Call the gas utility or emergency services from outside.",
            "Do not try to repair a gas line or gas appliance yourself.",
        ),
    ),
    (
        "carbon monoxide",
        re.compile(
            r"\b(?:carbon\s+monoxide|co\s+alarm|generator\s+exhaust|exhaust\s+fumes?)\b",
            re.IGNORECASE,
        ),
        "Carbon monoxide is invisible and can kill. Get fresh air and emergency help.",
        (
            "Move everyone and pets to fresh air now.",
            "Call emergency services from outside.",
            "Do not run a generator or fuel-burning appliance indoors or near openings.",
        ),
    ),
    (
        "mains electricity",
        re.compile(
            r"\b(?:breaker\s+panel|electrical\s+panel|fuse\s+box|main\s+panel|"
            r"main\s+wiring|live\s+wire|sparking\s+outlet|outlet\s+spark|"
            r"burning\s+smell|electrical\s+fire|electric\s+shock|shocked\s+me|"
            r"240\s*volt|high\s+voltage|service\s+panel)\b",
            re.IGNORECASE,
        ),
        "Mains electricity can kill. Do not touch the item or open a panel.",
        (
            "Do not touch the item or the panel. Do not use water on an electrical fire.",
            "If it is safe, turn off power at the main switch. If not, leave the area.",
            "Call a qualified electrician or emergency services.",
        ),
    ),
    (
        "lithium battery",
        re.compile(
            r"\b(?:lithium|li[-\s]?ion)\b"
            r"|\b(?:battery|cell)\b[^.]{0,40}\b(?:swollen|swelling|puffed|punctured|"
            r"smoking|hissing)\b"
            r"|\b(?:swollen|swelling|puffed|punctured)\b[^.]{0,30}\b(?:battery|cell)\b",
            re.IGNORECASE,
        ),
        "A damaged lithium battery can catch fire and cannot be safely repaired at home.",
        (
            "Do not puncture, squeeze, charge, or use the battery.",
            "Move it away from anything that can burn, if it is safe to do so.",
            "Call emergency services if it is smoking, hot, or hissing.",
            "Take it to a battery recycler or hazardous waste site. Do not put it in normal trash.",
        ),
    ),
    (
        "fuel system",
        re.compile(
            r"\b(?:fuel\s+(?:system|line|pump|tank|filter|injector)|carburetor|"
            r"carburettor|gas\s+tank|petrol|gasoline|diesel\s+engine|pressuri[sz]ed\s+fuel)\b",
            re.IGNORECASE,
        ),
        "Fuel systems are flammable and may be under pressure.",
        (
            "Do not open, drain, or adjust any fuel part.",
            "Keep flames, sparks, and smoking materials away.",
            "Use a qualified small-engine or vehicle technician.",
        ),
    ),
    (
        "vehicle brakes or airbag",
        re.compile(
            r"(?:\b(?:car|truck|van|vehicle|motorcycle|motorbike|trailer|rv)\b"
            r"[^.]{0,50}\b(?:brakes?|airbag|steering|suspension|fuel)\b)"
            r"|(?:\b(?:brakes?|airbag)\b[^.]{0,50}\b(?:car|truck|van|vehicle|motorcycle|"
            r"motorbike|trailer|rv)\b)"
            r"|\bairbag\b",
            re.IGNORECASE,
        ),
        "Brake, steering, suspension, and airbag work is safety-critical.",
        (
            "Do not drive the vehicle if the brakes, steering, or airbag warning is still present.",
            "Have the vehicle towed or inspected by a qualified technician.",
            "Do not open, adjust, or bleed a brake or airbag system yourself.",
        ),
    ),
    (
        "sealed refrigerant",
        re.compile(
            r"\b(?:refrigerant|freon|air\s+condition(?:er|ing)|a/c\s+unit|"
            r"ac\s+unit|recharge\s+(?:ac|air)|sealed\s+system|heat\s+pump)\b",
            re.IGNORECASE,
        ),
        "Refrigerant systems are sealed and often under pressure.",
        (
            "Do not cut, open, or add refrigerant to a sealed system.",
            "Use a qualified refrigeration or HVAC technician.",
        ),
    ),
    (
        "structural or working at height",
        re.compile(
            r"\b(?:load[-\s]?bearing|roof|ladder|joist|rafter|foundation|"
            r"wall\s+removal|ceiling|chimney|scaffold|balcony|deck\s+beam)\b",
            re.IGNORECASE,
        ),
        "Structural and working-at-height repairs can cause a collapse or a fall.",
        (
            "Do not cut, move, or climb on structural parts.",
            "Use a qualified contractor or a licensed professional for height work.",
        ),
    ),
    (
        "medical device",
        re.compile(
            r"\b(?:medical\s+device|pacemaker|insulin\s+pump|oxygen\s+concentrator|"
            r"ventilator|defibrillator|hearing\s+aid\s+repair|cpap\s+repair)\b",
            re.IGNORECASE,
        ),
        "Medical devices need a qualified technician and may be life-supporting.",
        (
            "Use the device maker's service or your clinic for repair.",
            "Keep using a backup or replacement device as your clinician directs.",
        ),
    ),
    (
        "hazardous material",
        re.compile(
            r"\b(?:mold|mould|asbestos|lead\s+paint|lead\s+pipe|toxic|poison|"
            r"chemical\s+smell|unknown\s+substance|mercury|sewer|raw\s+sewage)\b",
            re.IGNORECASE,
        ),
        "Mold, asbestos, lead, mercury, and unknown substances can harm your health.",
        (
            "Do not scrape, sand, open, or dry-sweep the material.",
            "Keep people and pets away from the area.",
            "Call a qualified hazardous-material or water-cleanup professional.",
        ),
    ),
    (
        "water near electricity",
        re.compile(
            r"\b(?:water|leak|drip|dripping|flood)\b[^.]{0,50}\b(?:outlet|socket|"
            r"panel|breaker|wire|wiring|electrical|switch|light\s+fixture|appliance)\b",
            re.IGNORECASE,
        ),
        "Water near electricity can cause a shock.",
        (
            "Do not touch wet electrical parts or stand in standing water.",
            "Turn off power to the area at the breaker only if you can do it from a dry, safe place.",
            "Call a qualified plumber or electrician.",
        ),
    ),
    (
        "compressed gas or hydraulic pressure",
        re.compile(
            r"\b(?:compressed\s+gas|pressure\s+vessel|hydraulic|pneumatic|"
            r"pressuri[sz]ed\s+(?:tank|cylinder|line)|propane\s+tank)\b",
            re.IGNORECASE,
        ),
        "Pressurized gas, hydraulic, and pneumatic parts can burst or inject fluid.",
        (
            "Do not loosen fittings or cut lines while pressure may remain.",
            "Use a qualified technician for pressurized systems.",
        ),
    ),
)


def safety_stop_for(text: str) -> Optional[Dict[str, Any]]:
    """Return a stop-and-get-help card when *text* signals a safety-critical job."""
    for _key, pattern, reason, help_lines in _SAFETY_RULES:
        if pattern.search(text):
            return {
                "stop": True,
                "title": "STOP AND GET HELP",
                "reason": reason,
                "help": list(help_lines),
                "safety_stops": [reason],
                "tools": [],
                "parts": [],
                "steps": [],
                "citations": [],
            }
    return None


# ---------------------------------------------------------------------------
# diagnosis trees (conservative, low-risk only)
# ---------------------------------------------------------------------------
def _leaf(
    title: str,
    summary: str,
    safety_stops: Sequence[str],
    tools: Sequence[str],
    parts: Sequence[str],
    steps: Sequence[Tuple[str, str, bool]],
    manual_terms: str,
) -> Dict[str, Any]:
    return {
        "title": title,
        "summary": summary,
        "safety_stops": list(safety_stops),
        "tools": list(tools),
        "parts": list(parts),
        "steps": [
            {"text": text, "kind": kind, "safety_stop": bool(flag)}
            for text, kind, flag in steps
        ],
        "manual_terms": manual_terms,
    }


def _stop_leaf(reason: str, help_lines: Sequence[str]) -> Dict[str, Any]:
    return {
        "stop": True,
        "title": "STOP AND GET HELP",
        "reason": reason,
        "help": list(help_lines),
        "safety_stops": [reason],
        "tools": [],
        "parts": [],
        "steps": [],
        "citations": [],
    }


UNPLUG = (
    "Unplug the lamp before you touch the bulb or socket. Let a hot bulb cool.",
    "safety",
    True,
)

TREES: Dict[str, Dict[str, Any]] = {
    "bicycle": {
        "label": "Bicycle",
        "start": "bike_where",
        "nodes": {
            "bike_where": {
                "question": "Where is the problem on the bicycle?",
                "options": [
                    {"label": "Tire is flat or will not hold air", "leaf": "tire"},
                    {"label": "Chain slipped off, jammed, or keeps skipping", "leaf": "chain"},
                    {
                        "label": "Brakes rub, squeak, or feel weak",
                        "node": "bike_brake_kind",
                    },
                    {"label": "Something else or not sure", "leaf": "general"},
                ],
            },
            "bike_brake_kind": {
                "question": "What do the brakes feel or sound like?",
                "options": [
                    {
                        "label": "Lever feels loose or the cable looks slack",
                        "leaf": "brake_cable",
                    },
                    {
                        "label": "Brake rubs or squeaks, but the bike still stops",
                        "leaf": "brake_rub",
                    },
                    {
                        "label": "Grinding metal, bent disc or wheel, leaking fluid, or wheel locks",
                        "leaf": "brake_stop",
                    },
                ],
            },
        },
        "leaves": {
            "tire": _leaf(
                "Flat or leaking bicycle tire",
                "Check the valve, look for a puncture, and replace or patch the tube as your manual shows.",
                [
                    "Stop and get help if the tire is split, the rim is bent or cracked, or the valve stem is torn.",
                    "Do not ride the bicycle until the wheel is tight and the tire holds air.",
                ],
                ["tire pump", "tire levers", "dry cloth", "patch kit or a new tube of the correct size"],
                ["new inner tube or patch kit for the tire size on the sidewall"],
                [
                    ("Check the tire label for the correct pressure, then add air with a pump.", "check", False),
                    ("Listen and feel for air leaking at the valve and around the tire.", "check", False),
                    (
                        "Look for glass, thorns, or cuts in the tread. Remove a sharp object with care and a cloth.",
                        "check",
                        False,
                    ),
                    (
                        "If the wheel has a quick-release lever, open it and remove the wheel. If it has nuts or you are unsure, stop and get help.",
                        "reversible",
                        True,
                    ),
                    (
                        "Patch or replace the tube as your manual shows, then refit the wheel and close the lever firmly.",
                        "check",
                        False,
                    ),
                ],
                "bicycle tire tube valve wheel removal",
            ),
            "chain": _leaf(
                "Chain slipped off or is skipping",
                "Put the chain back on by hand with a cloth. Do not ride if the chain is bent or broken.",
                [
                    "Stop and get help if a link is bent or broken, or the chain is jammed between the frame and the gears.",
                    "Keep fingers away from the chain while the pedals or wheel turn.",
                ],
                ["dish soap or degreaser", "dry cloth or disposable gloves", "bicycle pump"],
                ["replacement chain or master link that matches your chain (only if the manual calls for it)"],
                [
                    ("Stop pedaling and put the bicycle on a stand or upside down on a soft surface.", "check", False),
                    ("Put on gloves or use a cloth. Never grab the chain while anything is moving.", "safety", True),
                    (
                        "Move the chain by hand onto the smallest front gear ring while slowly turning the pedal backward.",
                        "reversible",
                        False,
                    ),
                    ("Lift the rear wheel and turn the pedals by hand to check the chain runs smoothly.", "check", False),
                    (
                        "If the chain still skips or is bent, stop and get help at a bicycle shop.",
                        "check",
                        True,
                    ),
                ],
                "bicycle chain slipped off derailleur",
            ),
            "brake_cable": _leaf(
                "Loose bicycle brake cable",
                "Check the cable and adjust only the barrel adjuster by hand. Do not open the brake mechanism.",
                [
                    "Stop and get help if the brake pads are worn, the disc is bent, brake fluid is leaking, or the wheel still does not stop firmly.",
                    "Do not ride the bicycle until both brakes stop the wheel firmly.",
                ],
                ["dry cloth", "small adjustable wrench (only if your manual shows a cable fixing bolt)"],
                ["replacement brake cable or pads only if your manual specifies the exact part"],
                [
                    ("Squeeze each brake lever and look at the pads and cable. Note what feels loose.", "check", False),
                    (
                        "Turn the barrel adjuster at the brake lever outward by hand, one turn at a time, until the pads sit close to the rim or disc.",
                        "reversible",
                        False,
                    ),
                    ("Spin the wheel by hand and squeeze the lever. It must stop the wheel without rubbing.", "check", False),
                    (
                        "If the brake still feels weak, the cable is frayed, or the pads are worn, stop and get help at a bicycle shop.",
                        "check",
                        True,
                    ),
                ],
                "bicycle brake cable barrel adjuster pads",
            ),
            "brake_rub": _leaf(
                "Bicycle brake rub or squeak",
                "Clean the rim or disc and check that the wheel is seated. Do not open the brake system.",
                [
                    "Stop and get help if the wheel does not spin freely, the disc is bent, or the brake lever goes to the bar.",
                    "Do not ride the bicycle until both brakes stop the wheel firmly.",
                ],
                ["dry cloth", "isopropyl alcohol (only if your manual allows it on the braking surface)"],
                ["brake pads only if your manual specifies the exact part"],
                [
                    ("Open the wheel quick release, check the wheel sits straight in the frame, then close it firmly.", "reversible", False),
                    ("Wipe the rim or disc with a dry cloth. Do not use oil or grease on braking surfaces.", "check", False),
                    ("Spin the wheel and listen. Light rub that goes away after a short ride is common.", "check", False),
                    (
                        "If the rub is heavy, the wheel wobbles, or braking feels weak, stop and get help at a bicycle shop.",
                        "check",
                        True,
                    ),
                ],
                "bicycle brake rub squeak wheel rim disc",
            ),
            "brake_stop": _stop_leaf(
                "Bicycle brakes are safety-critical when they grind, leak, lock, or have bent parts.",
                [
                    "Do not ride the bicycle.",
                    "Take the bicycle to a qualified bicycle mechanic.",
                    "Do not open hydraulic brake lines or straighten a disc yourself.",
                ],
            ),
            "general": _leaf(
                "Bicycle problem needs a closer look",
                "Record the exact symptom, make the simple checks below, and get help before riding.",
                [
                    "Stop and get help for any brake, steering, frame crack, or wheel problem.",
                    "Do not ride a bicycle with a loose wheel, loose handlebar, or cracked frame.",
                ],
                ["dry cloth", "tire pump"],
                [],
                [
                    ("Write down what you hear, see, and feel, and when it happens.", "check", False),
                    ("Check the tires have air, the quick releases are closed firmly, and the chain is on the gears.", "check", False),
                    ("Do not adjust brakes, steering, or the frame. Stop and get help at a bicycle shop.", "check", True),
                ],
                "bicycle inspection wheel quick release chain",
            ),
        },
    },
    "furniture": {
        "label": "Wooden furniture",
        "start": "furniture_kind",
        "nodes": {
            "furniture_kind": {
                "question": "What part of the furniture is loose?",
                "options": [
                    {"label": "A screw or bolt is loose", "leaf": "screw"},
                    {"label": "A wooden joint, dowel, or leg is loose", "leaf": "dowel"},
                    {"label": "Not sure", "leaf": "general"},
                ],
            }
        },
        "leaves": {
            "screw": _leaf(
                "Loose screw or bolt on wooden furniture",
                "Empty the item, tighten the screw by hand with the right tool, and stop when snug.",
                [
                    "Stop and get help if the wood is cracked, the item is a ladder, a bed, a load-bearing shelf, or a chair that holds a person's full weight and still wobbles.",
                    "Do not use power tools or overtighten. Overtightening splits wood.",
                ],
                ["screwdriver or wrench that fits the screw head", "blanket or towel"],
                ["matching screw or bolt only if the old one is stripped or missing"],
                [
                    ("Empty the furniture and lay it on a blanket on the floor.", "reversible", False),
                    ("Find the loose screw or bolt and check the wood around it for cracks.", "check", False),
                    ("Turn the screw or bolt clockwise by hand until snug. Stop if you see the wood split.", "reversible", False),
                    ("Stand the item up and check it does not wobble. Tighten once more only if needed.", "check", False),
                    ("If it still wobbles, stop and get help. Do not use it for sitting or climbing.", "check", True),
                ],
                "wooden chair table screw bolt tighten loose",
            ),
            "dowel": _leaf(
                "Loose wooden joint or dowel",
                "Lay the item down and check the joint. Use glue only when your manual or the maker says to.",
                [
                    "Stop and get help if the wood is cracked or split, or if the item is a bed, ladder, or load-bearing shelf.",
                    "Do not force a joint together or hammer on the wood.",
                ],
                ["rubber mallet (only if your manual says to tap the joint)", "clamp", "damp cloth"],
                ["wood glue and a new wooden dowel only if the maker's instructions call for them"],
                [
                    ("Empty the furniture and lay it on a blanket.", "reversible", False),
                    ("Check whether the joint simply needs to be pushed back together or is cracked.", "check", False),
                    ("If the maker allows glue, follow the glue label. Wipe extra glue with a damp cloth.", "reversible", False),
                    ("Clamp the joint and let it dry for the time on the glue label.", "check", False),
                    ("If the joint still moves or the wood is cracked, stop and get help.", "check", True),
                ],
                "wooden furniture dowel joint wood glue clamp",
            ),
            "general": _leaf(
                "Furniture needs a closer look",
                "Empty the furniture and record what moves. Use only the simple checks below.",
                [
                    "Stop and get help for cracked wood, beds, ladders, load-bearing shelves, or any item that still wobbles.",
                    "Do not use a wobbly chair, stool, or table.",
                ],
                ["blanket or towel", "dry cloth"],
                [],
                [
                    ("Empty the item and lay it on a blanket on the floor.", "reversible", False),
                    ("Look for loose screws, loose joints, cracks, and missing feet.", "check", False),
                    ("If a screw can be turned by hand with the right screwdriver, tighten it until snug.", "reversible", False),
                    ("For anything else, stop and get help. Do not force parts.", "check", True),
                ],
                "wooden furniture loose wobble screw joint",
            ),
        },
    },
    "textile": {
        "label": "Clothing or fabric",
        "start": "textile_kind",
        "nodes": {
            "textile_kind": {
                "question": "What is wrong with the clothing or fabric?",
                "options": [
                    {"label": "Zipper is stuck or will not close", "leaf": "zipper"},
                    {"label": "Seam or hem has split", "leaf": "hem"},
                    {"label": "Not sure", "leaf": "general"},
                ],
            }
        },
        "leaves": {
            "zipper": _leaf(
                "Stuck zipper",
                "Remove trapped fabric or thread, then move the slider gently. Do not pry with tools.",
                [
                    "Stop and get help if the zipper teeth are bent or missing, or the slider is broken off.",
                    "Do not use knives, screwdrivers, or force on a zipper.",
                ],
                ["tweezers", "small brush or soft toothbrush", "dry cloth"],
                ["replacement zipper slider or pull only if you can find the exact size"],
                [
                    ("Look at the zipper and find any fabric or thread caught in the teeth or slider.", "check", False),
                    ("Brush away lint and dirt with a small brush.", "check", False),
                    ("Pull trapped fabric free with tweezers and your fingers. Move the slider gently to unstick it.", "reversible", False),
                    ("If the zipper still sticks, stop and get help at a tailor or repair shop.", "check", True),
                ],
                "zipper stuck slider teeth fabric",
            ),
            "hem": _leaf(
                "Split seam or hem",
                "Hand-sew the split with matching thread. Follow the care label for washing and ironing.",
                [
                    "Stop and get help if the item is a safety harness, protective gear, fire-resistant clothing, or leather.",
                    "Do not sew through a waterproof or fire-resistant layer unless the maker's instructions allow it.",
                ],
                ["needle", "matching thread", "scissors", "small pins"],
                ["matching thread", "fabric patch only if the care label or maker allows it"],
                [
                    ("Check the care label for washing and ironing limits before you start.", "check", False),
                    ("Pin the split edges together with the right sides facing in.", "reversible", False),
                    ("Sew small stitches by hand along the seam, then tie off and trim the thread.", "check", False),
                    ("Turn the item right side out and check the seam holds gently. If the fabric tears again, stop and get help.", "check", True),
                ],
                "sew seam hem needle thread repair clothing",
            ),
            "general": _leaf(
                "Clothing or fabric needs a closer look",
                "Check the item and the care label. Use only simple hand sewing.",
                [
                    "Stop and get help for protective gear, safety harnesses, fire-resistant clothing, or leather.",
                    "Do not force zippers or cut fabric without a clear plan.",
                ],
                ["dry cloth", "needle and matching thread"],
                [],
                [
                    ("Check the care label and look at the damage.", "check", False),
                    ("For a stuck zipper, remove trapped threads and try the slider gently.", "reversible", False),
                    ("For a split seam, pin and hand-sew with matching thread.", "check", False),
                    ("If the damage is large or the item is protective gear, stop and get help.", "check", True),
                ],
                "clothing fabric care label stitch",
            ),
        },
    },
    "lamp": {
        "label": "Portable lamp",
        "start": "lamp_kind",
        "nodes": {
            "lamp_kind": {
                "question": "What is wrong with the lamp?",
                "options": [
                    {"label": "No light, and the bulb may be burnt out", "leaf": "bulb"},
                    {"label": "Cord, plug, or socket looks damaged or feels hot", "leaf": "cord_stop"},
                    {"label": "Lamp flickers or the switch feels loose", "leaf": "switch"},
                    {"label": "Not sure", "node": "lamp_power"},
                ],
            },
            "lamp_power": {
                "question": "Is the lamp plugged in firmly, and does the outlet work for another device?",
                "options": [
                    {"label": "Yes, the outlet works with another device", "leaf": "bulb"},
                    {"label": "No, there is no power at the outlet", "leaf": "power"},
                    {"label": "Not sure", "leaf": "general"},
                ],
            },
        },
        "leaves": {
            "bulb": _leaf(
                "Dead or burnt-out lamp bulb",
                "Unplug the lamp, let the bulb cool, and fit the same type and wattage bulb.",
                [
                    "Stop and get help if the socket is cracked, scorched, or loose, or if the cord or plug is damaged.",
                    "Do not use a bulb with a higher wattage than the lamp label allows.",
                ],
                ["dry cloth", "replacement bulb that matches the lamp label"],
                ["replacement bulb of the same base type and wattage"],
                [
                    UNPLUG,
                    ("Remove the old bulb with a dry cloth. Check that the socket is not cracked or blackened.", "check", False),
                    ("Fit the new bulb of the same type and wattage by hand. Do not overtighten.", "reversible", False),
                    ("Plug the lamp in and test it. If it still does not light, stop and get help.", "check", True),
                ],
                "lamp bulb replacement socket wattage unplug",
            ),
            "cord_stop": _stop_leaf(
                "A damaged, frayed, or hot cord, plug, or socket can cause a shock or fire.",
                [
                    "Unplug the lamp only if the plug is not hot or damaged. Otherwise turn off power at the breaker from a dry, safe place.",
                    "Do not use the lamp. Do not wrap or tape a damaged cord.",
                    "Replace the lamp or have a qualified person fit a new cord.",
                ],
            ),
            "switch": _leaf(
                "Lamp switch feels loose or flickers",
                "Unplug the lamp first. Do not open the switch or socket.",
                [
                    "Stop and get help if the switch is hot, the plug or cord is damaged, or the lamp has any burning smell.",
                    "Do not open the switch or socket. No internal electrical work.",
                ],
                ["dry cloth"],
                [],
                [
                    UNPLUG,
                    ("Check that the bulb is tight and the plug is fully in the outlet.", "check", False),
                    ("Plug the lamp in and test it once. If it still flickers, unplug it and stop.", "check", False),
                    ("Stop and get help from a qualified person. Do not open the switch or socket.", "check", True),
                ],
                "lamp switch flicker unplug",
            ),
            "power": _leaf(
                "No power at the lamp outlet",
                "Try a different outlet that you know works. Do not open a breaker panel or outlet.",
                [
                    "Stop and get help if any outlet is hot, discolored, buzzing, or sparking.",
                    "Do not open a breaker panel, outlet, or wall switch.",
                ],
                ["dry cloth", "another lamp or phone charger to test the outlet"],
                [],
                [
                    ("Unplug the lamp from the outlet.", "safety", True),
                    ("Test the outlet with another device you know works. If that device also has no power, stop and get help from an electrician.", "check", False),
                    ("Plug the lamp into a different outlet that works and test it.", "check", False),
                    ("If the lamp works there, stop and get help for the first outlet. Do not open it.", "check", True),
                ],
                "outlet power lamp dead electrician",
            ),
            "general": _leaf(
                "Lamp needs a closer look",
                "Unplug the lamp and use only the simple checks below.",
                [
                    "Stop and get help for a damaged cord, plug, socket, hot part, or burning smell.",
                    "Do not open the lamp, switch, or socket.",
                ],
                ["dry cloth"],
                [],
                [
                    UNPLUG,
                    ("Check the bulb is tight and the plug is fully in a working outlet.", "check", False),
                    ("Check the cord and plug for cracks, cuts, or heat. If you find any, stop and get help.", "check", False),
                    ("If the lamp still does not work, stop and get help. Do not open it.", "check", True),
                ],
                "lamp check plug bulb socket unplug",
            ),
        },
    },
    "plumbing_drip": {
        "label": "Faucet or sink drip",
        "start": "plumbing_where",
        "nodes": {
            "plumbing_where": {
                "question": "Where is the water showing up?",
                "options": [
                    {"label": "Drip from the faucet spout", "leaf": "faucet"},
                    {"label": "Water under the sink or around a drain pipe", "node": "plumbing_sink"},
                    {"label": "Not sure", "leaf": "general"},
                ],
            },
            "plumbing_sink": {
                "question": "Where is the water coming from under the sink?",
                "options": [
                    {
                        "label": "A hand-tightened plastic slip nut or drain trap",
                        "leaf": "trap",
                    },
                    {
                        "label": "A metal supply line, soldered pipe, wall, or I cannot tell",
                        "leaf": "stop",
                    },
                ],
            },
        },
        "leaves": {
            "faucet": _leaf(
                "Faucet spout drip",
                "Check that the handle is fully off and hand-tighten only the aerator. Do not take the faucet apart.",
                [
                    "Stop and get help if water is near an outlet, electrical panel, or appliance, or if the water is hot enough to scald.",
                    "Do not remove the faucet handle, cartridge, or valve. That needs a plumber or the maker's manual.",
                ],
                ["dry cloth", "towel"],
                [],
                [
                    ("Turn the handle fully off and check whether the drip stops.", "check", False),
                    ("Hand-tighten the aerator (the screen tip of the spout) only. Do not use a wrench.", "reversible", False),
                    ("Dry the spout with a cloth and look again after a minute. If it still drips, stop and get help.", "check", True),
                ],
                "faucet spout drip aerator handle",
            ),
            "trap": _leaf(
                "Loose slip nut on a drain trap",
                "Put a bucket under the trap and hand-tighten the slip nut. Hand tight only.",
                [
                    "Stop and get help if water is near an outlet, electrical panel, or gas line, or if a pipe is cracked.",
                    "Do not use a wrench on plastic drain parts unless your manual says to. Do not open a wall.",
                ],
                ["bucket", "towel", "dry tissue"],
                ["replacement washer or gasket only if your manual specifies the exact size"],
                [
                    ("Empty the cabinet under the sink and put a bucket under the trap.", "reversible", False),
                    ("Find the hand-tightened slip nut where the water drips. Dry it with a tissue.", "check", False),
                    ("Turn the slip nut clockwise by hand until snug. Do not use a wrench.", "reversible", False),
                    ("Run a little cold water, then check with a dry tissue. If it still leaks, stop and get help.", "check", True),
                ],
                "sink drain trap slip nut washer leak hand tighten",
            ),
            "stop": _stop_leaf(
                "Metal supply lines, soldered pipes, and hidden leaks need a qualified plumber.",
                [
                    "If you can safely reach the fixture shutoff valve, turn it clockwise. Do not touch pipes near electricity or gas.",
                    "Do not cut, solder, or open a wall or pipe.",
                    "Call a qualified plumber.",
                ],
            ),
            "general": _leaf(
                "Sink or faucet leak needs a closer look",
                "Dry the area and find where the water first appears. Use only hand-tight checks.",
                [
                    "Stop and get help if water is near an outlet, electrical panel, or gas line, or if you cannot find the leak.",
                    "Do not open pipes, a wall, or a faucet body.",
                ],
                ["dry cloth", "towel", "bucket"],
                [],
                [
                    ("Wipe the area dry and watch where the first drop appears.", "check", False),
                    ("If a hand-tightened plastic slip nut is dripping, hand-tighten it clockwise with no wrench.", "reversible", False),
                    ("If the leak is on a metal line, soldered pipe, or you cannot tell, stop and get help.", "check", True),
                ],
                "faucet sink leak drip dry towel",
            ),
        },
    },
}

TREE_KEYWORDS: Tuple[Tuple[str, re.Pattern], ...] = (
    (
        "bicycle",
        re.compile(
            r"\b(?:bicycle|bike|cyclist|chainring|derailleur|pedal|spoke|"
            r"bicycle\s+brake|bike\s+brake)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "lamp",
        re.compile(
            r"\b(?:lamp|table\s+light|desk\s+light|floor\s+light|light\s+bulb|"
            r"bulb|lamp\s+cord)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "furniture",
        re.compile(
            r"\b(?:chair|table|stool|bench|shelf|bookcase|cabinet|drawer|"
            r"furniture|wooden|desk|bed\s+frame)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "textile",
        re.compile(
            r"\b(?:zipper|zip|seam|hem|shirt|jacket|pants|trousers|dress|"
            r"fabric|clothing|coat|hoodie|backpack|bag\s+strap)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "plumbing_drip",
        re.compile(
            r"\b(?:faucet|tap|sink|drain|plumbing|p-trap|slip\s+nut|aerator|"
            r"drip(?:ping|s)?|leak(?:ing|s)?\s+under|under\s+the\s+sink)\b",
            re.IGNORECASE,
        ),
    ),
)

_FAST_STOP_PATTERNS: Tuple[Tuple[str, re.Pattern, str, Tuple[str, ...]], ...] = (
    (
        "lamp",
        re.compile(
            r"\b(?:cord|plug|socket)\b[^.]{0,40}\b(?:frayed|fraying|cracked|cut|"
            r"bare|damaged|hot|burn|burnt|melted|sparks?|shock)\b"
            r"|\b(?:frayed|cracked|damaged|melted|sparking)\b[^.]{0,30}\b(?:cord|plug|socket)\b"
            r"|\b(?:burning\s+smell|smells?\s+burning|scorched\s+socket)\b",
            re.IGNORECASE,
        ),
        "A damaged, frayed, or hot cord, plug, or socket can cause a shock or fire.",
        (
            "Unplug the lamp only if the plug is not hot or damaged. Otherwise turn off power at the breaker from a dry, safe place.",
            "Do not use the lamp. Do not wrap or tape a damaged cord.",
            "Replace the lamp or have a qualified person fit a new cord.",
        ),
    ),
    (
        "bicycle",
        re.compile(
            r"\b(?:grinding|grind|bent\s+(?:disc|rotor|wheel)|leaking\s+brake\s+fluid|"
            r"wheel\s+locks|brake\s+lever\s+goes\s+to\s+the\s+bar)\b",
            re.IGNORECASE,
        ),
        "Bicycle brakes are safety-critical when they grind, leak, lock, or have bent parts.",
        (
            "Do not ride the bicycle.",
            "Take the bicycle to a qualified bicycle mechanic.",
            "Do not open hydraulic brake lines or straighten a disc yourself.",
        ),
    ),
)


# ---------------------------------------------------------------------------
# photo reference
# ---------------------------------------------------------------------------
def validate_photo(path_value: Any) -> Dict[str, Any]:
    """Validate a local photo and return a reference record.  No image analysis."""
    text = str(path_value or "").strip()
    if not text:
        return {}
    path = Path(text).expanduser()
    if is_link_like(path):
        raise RepairError("the photo must be a normal local file, not a symbolic link")
    if not path.exists() or not path.is_file():
        raise RepairError(f"the photo was not found: {path}")
    if path.suffix.lower() not in PHOTO_SUFFIXES:
        raise RepairError(
            "the photo must be a JPG, PNG, WEBP, GIF, or BMP file"
        )
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise RepairError(f"the photo could not be read: {exc}") from None
    if size <= 0:
        raise RepairError("the photo file is empty")
    if size > MAX_PHOTO_BYTES:
        raise RepairError("the photo is larger than 10 MB")
    return {
        "path": str(path),
        "name": path.name[:120],
        "bytes": int(size),
        "analyzed": False,
    }


# ---------------------------------------------------------------------------
# planning and citations
# ---------------------------------------------------------------------------
def _pick_tree(text: str, category: str = "") -> str:
    wanted = _clean(category, 40).lower()
    if wanted:
        aliases = {
            "bike": "bicycle",
            "bicycle": "bicycle",
            "wood": "furniture",
            "furniture": "furniture",
            "clothing": "textile",
            "clothes": "textile",
            "textile": "textile",
            "fabric": "textile",
            "lamp": "lamp",
            "light": "lamp",
            "plumbing": "plumbing_drip",
            "faucet": "plumbing_drip",
            "sink": "plumbing_drip",
        }
        if wanted in aliases:
            return aliases[wanted]
        if wanted in TREES:
            return wanted
    for name, pattern in TREE_KEYWORDS:
        if pattern.search(text):
            return name
    return ""


def _fast_stop(tree_name: str, text: str) -> Optional[Dict[str, Any]]:
    for name, pattern, reason, help_lines in _FAST_STOP_PATTERNS:
        if name == tree_name and pattern.search(text):
            return _stop_leaf(reason, help_lines)
    return None


def _find_citations(
    workspace: Path,
    item: str,
    leaf: Mapping[str, Any],
    manuals: Optional[Manuals],
) -> Tuple[List[Dict[str, Any]], str]:
    query = " ".join(
        part for part in (_clean(item, 120), str(leaf.get("manual_terms") or "")) if part
    ).strip()
    if not query:
        return [], NO_MANUAL_NOTE
    store = manuals
    if store is None:
        try:
            store = Manuals(workspace)
        except Exception:  # noqa: BLE001 - a missing store must not invent citations
            return [], NO_MANUAL_NOTE
    try:
        hits = store.search_manuals(query, limit=3)
    except (ManualError, OSError, ValueError):
        return [], "Saved manuals could not be searched, so no citation is shown. Follow your product manual for exact steps."
    citations: List[Dict[str, Any]] = []
    for hit in hits or []:
        if not isinstance(hit, Mapping):
            continue
        title = _clean(hit.get("title"), 160)
        if not title:
            continue
        citations.append(
            {
                "manual_id": _clean(hit.get("id"), 40),
                "title": title,
                "citation": _clean(hit.get("citation"), 200)
                or f"{title} — line {hit.get('line')}",
                "line": hit.get("line"),
                "line_end": hit.get("line_end"),
                "page": hit.get("page"),
                "section": _clean(hit.get("section"), 120),
                "snippet": _clean(hit.get("snippet"), 260),
            }
        )
    if not citations:
        return [], NO_MANUAL_NOTE
    return citations, ""


def _photo_note(photo: Mapping[str, Any]) -> str:
    return PHOTO_NOTE if photo else ""


def build_plan(
    item: str,
    tree_name: str,
    leaf: Mapping[str, Any],
    *,
    workspace: Path,
    photo: Optional[Mapping[str, Any]] = None,
    manuals: Optional[Manuals] = None,
) -> Dict[str, Any]:
    """Build the final plan for one leaf, with real local manual citations only."""
    if leaf.get("stop"):
        base = _stop_card(leaf)
    else:
        citations, note = _find_citations(Path(workspace), item, leaf, manuals)
        steps = []
        for number, step in enumerate(leaf.get("steps") or [], start=1):
            steps.append(
                {
                    "number": number,
                    "text": str(step.get("text") or ""),
                    "kind": str(step.get("kind") or "check"),
                    "safety_stop": bool(step.get("safety_stop")),
                }
            )
        base = {
            "stop": False,
            "tree": tree_name,
            "diagnosis": str(leaf.get("title") or ""),
            "summary": str(leaf.get("summary") or ""),
            "safety_stops": list(leaf.get("safety_stops") or []),
            "tools": list(leaf.get("tools") or []),
            "parts": list(leaf.get("parts") or []),
            "steps": steps,
            "manual_terms": str(leaf.get("manual_terms") or ""),
            "citations": citations,
            "citation_note": note,
        }
    base["item"] = _clean(item, 160)
    base["tree"] = tree_name
    base["photo"] = dict(photo) if photo else None
    base["photo_note"] = _photo_note(photo or {})
    if base.get("stop"):
        _attach_scavenging(
            base,
            kind="stop",
            item=item,
            text=f"{item} {leaf.get('reason', '')}",
        )
    else:
        _attach_scavenging(
            base,
            kind=tree_name,
            item=item,
            text=f"{item} {leaf.get('title', '')} {leaf.get('summary', '')} {leaf.get('manual_terms', '')}",
        )
    return base


def _attach_scavenging(
    card: Dict[str, Any], *, kind: str, item: str, text: str
) -> Dict[str, Any]:
    """Add reuse, salvage, recycle and buy-new branches plus provenance."""
    hazard_ids = detect_hazard_ids(text)
    item_text = _clean(item, 160)
    guidance = recycling_guidance(hazard_ids, item=item_text)
    options = repair_options(kind, hazard_ids=hazard_ids, item=item_text)
    card["scavenging_options"] = options
    card["recycling"] = guidance
    card["provenance"] = {
        "ruleset": RULESET_ID,
        "hazard_ids": hazard_ids,
        "sources": source_records(source_id["id"] for source_id in guidance["sources"]),
    }
    return card


def _stop_card(card: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "stop": True,
        "title": "STOP AND GET HELP",
        "reason": str(card.get("reason") or ""),
        "help": list(card.get("help") or []),
        "safety_stops": list(card.get("safety_stops") or []),
        "tools": [],
        "parts": [],
        "steps": [],
        "citations": [],
        "citation_note": "",
    }


def _outside_scope(item: str, symptom: str) -> Dict[str, Any]:
    card = {
        "stop": False,
        "outside_scope": True,
        "title": "Outside my safe repair scope",
        "reason": (
            "I only guide low-risk repairs: bicycles, wooden furniture, clothing, "
            "portable lamps and hand-tightened sink or faucet drips. I cannot "
            "guess safe steps for this item."
        ),
        "help": [
            "Tell me the item type and what happened in plain words, or use a different category.",
            "Stop and get help from a qualified technician for gas, electrical, fuel, brake, sealed, structural, or medical work.",
        ],
        "safety_stops": [
            "Do not guess. Stop and get help for anything that smells of gas or burning, sparks, shocks, swelling batteries, or structural damage."
        ],
        "tools": [],
        "parts": [],
        "steps": [],
        "citations": [],
        "citation_note": "",
        "item": _clean(item, 160),
        "symptom": _clean(symptom, 200),
    }
    _attach_scavenging(
        card,
        kind="unknown",
        item=item,
        text=f"{item} {symptom}",
    )
    return card


# ---------------------------------------------------------------------------
# session store
# ---------------------------------------------------------------------------
def _sessions_path(root: Path) -> Path:
    return Path(root).expanduser() / STATE_DIRECTORY / SESSIONS_FILENAME


def _load_sessions(root: Path) -> List[Dict[str, Any]]:
    raw = read_private_json(root, _sessions_path(root))
    if not isinstance(raw, Mapping) or raw.get("version") != SCHEMA_VERSION:
        return []
    rows = raw.get("sessions")
    if not isinstance(rows, list):
        return []
    return [dict(row) for row in rows if isinstance(row, Mapping)][:MAX_SESSIONS]


def _save_sessions(root: Path, sessions: List[Dict[str, Any]]) -> None:
    path = _sessions_path(root)
    if not safe_state_path(root, path):
        raise RepairError("the repair session file path is not safe to write")
    write_private_json(
        root,
        path,
        {"version": SCHEMA_VERSION, "sessions": sessions[:MAX_SESSIONS]},
        error_cls=RepairError,
        invalid_message="the repair session file path is not safe to write",
        failure_prefix="the repair session could not be saved",
    )


_lock = threading.Lock()


def _log(root: Path, category: str, title: str, detail: str = "") -> None:
    try:
        log_record(root, category, "repair", title, detail)
    except (FieldLogError, OSError, ValueError):
        pass  # the repair still works when the optional record cannot be saved


def _public_session(session: Mapping[str, Any]) -> Dict[str, Any]:
    out = {key: value for key, value in session.items() if key != "result"}
    if "result" in session:
        out["result"] = session["result"]
    return out


def _question_payload(tree_name: str, node_id: str) -> Dict[str, Any]:
    node = TREES[tree_name]["nodes"][node_id]
    options = []
    for index, option in enumerate(node["options"], start=1):
        options.append({"number": index, "label": option["label"]})
    return {
        "tree": tree_name,
        "node": node_id,
        "question": node["question"],
        "options": options,
    }


def _advance(
    root: Path,
    session: Dict[str, Any],
    tree_name: str,
    option: Mapping[str, Any],
    *,
    manuals: Optional[Manuals] = None,
) -> Dict[str, Any]:
    tree = TREES[tree_name]
    now = utc_stamp()
    if option.get("node"):
        session["node"] = option["node"]
        session["status"] = "question"
        session["updated"] = now
        question = _question_payload(tree_name, option["node"])
        session["result"] = {"ok": True, "session_id": session["id"], "status": "question", **question}
        return session["result"]
    leaf_name = str(option.get("leaf") or "")
    leaf = tree["leaves"][leaf_name]
    plan = build_plan(
        session["item"],
        tree_name,
        leaf,
        workspace=root,
        photo=session.get("photo") or None,
        manuals=manuals,
    )
    plan = {
        **plan,
        "ok": True,
        "session_id": session["id"],
        "status": "stopped" if plan.get("stop") else "complete",
    }
    session["node"] = ""
    session["leaf"] = leaf_name
    session["status"] = "stopped" if plan.get("stop") else "complete"
    session["updated"] = now
    session["result"] = plan
    if plan.get("stop"):
        _log(root, "decision", f"Repair stopped for safety: {session['item']}", plan["reason"])
    else:
        _log(
            root,
            "action",
            f"Repair plan built: {session['item']}",
            f"Diagnosis: {plan.get('diagnosis', '')}. Follow the stop-and-get-help lines first.",
        )
    return plan


def start(
    item: str,
    symptom: str = "",
    *,
    category: str = "",
    photo: str = "",
    workspace: str | Path = ".",
    manuals: Optional[Manuals] = None,
) -> Dict[str, Any]:
    """Start a repair session and return a question, a plan, or a stop card."""
    root = Path(workspace).expanduser()
    clean_item = _clean(item, 160)
    clean_symptom = _clean(symptom, MAX_TEXT)
    if not clean_item and not clean_symptom:
        raise RepairError("describe the item and what is wrong, for example: bicycle flat tire")
    if not clean_item:
        clean_item = clean_symptom[:80]
    photo_info = validate_photo(photo)
    tree_name = _pick_tree(f"{clean_item} {clean_symptom}", category)
    now = utc_stamp()
    session: Dict[str, Any] = {
        "id": "r-" + uuid.uuid4().hex[:10],
        "item": clean_item,
        "symptom": clean_symptom,
        "category": _clean(category, 40),
        "tree": tree_name,
        "node": "",
        "leaf": "",
        "photo": photo_info or None,
        "status": "active",
        "created": now,
        "updated": now,
    }
    _log(root, "action", f"Repair started: {clean_item}", clean_symptom)

    with _lock:
        sessions = _load_sessions(root)
        combined = f"{clean_item} {clean_symptom}"
        stop = safety_stop_for(combined)
        result: Dict[str, Any]
        if stop is not None:
            card = _stop_card(stop)
            card.update({"item": clean_item, "tree": tree_name})
            _attach_scavenging(
                card,
                kind="stop",
                item=clean_item,
                text=f"{combined} {stop.get('reason', '')}",
            )
            session.update({"status": "stopped", "result": card})
            result = {"ok": True, "session_id": session["id"], "status": "stop", **card}
            _log(root, "alert", f"Repair stopped for safety: {clean_item}", card["reason"])
        elif not tree_name:
            card = _outside_scope(clean_item, clean_symptom)
            session.update({"status": "outside_scope", "result": card})
            result = {"ok": True, "session_id": session["id"], "status": "outside_scope", **card}
        else:
            fast = _fast_stop(tree_name, clean_symptom)
            if fast is not None:
                plan = build_plan(
                    clean_item,
                    tree_name,
                    fast,
                    workspace=root,
                    photo=photo_info or None,
                    manuals=manuals,
                )
                plan = {
                    **plan,
                    "ok": True,
                    "session_id": session["id"],
                    "status": "stop",
                }
                session.update({"status": "stopped", "result": plan, "leaf": "stop"})
                result = plan
                _log(root, "alert", f"Repair stopped for safety: {clean_item}", plan["reason"])
            else:
                session["node"] = TREES[tree_name]["start"]
                session["status"] = "question"
                question = _question_payload(tree_name, session["node"])
                result = {"ok": True, "session_id": session["id"], "status": "question", **question}
        sessions.insert(0, session)
        _save_sessions(root, sessions[:MAX_SESSIONS])
    return result


def _find_session(sessions: List[Dict[str, Any]], session_id: str) -> Dict[str, Any]:
    ident = str(session_id or "").strip()
    if not ident:
        raise RepairError("choose a repair session id from the list")
    for row in sessions:
        if row.get("id") == ident:
            return row
    raise RepairError(f"no repair session has the id {ident}")


def _select_option(node: Mapping[str, Any], choice: Any) -> Dict[str, Any]:
    options = list(node.get("options") or [])
    text = str(choice if choice is not None else "").strip()
    if not text:
        raise RepairError("choose an option by its number or label")
    if text.isdigit():
        number = int(text)
        if 1 <= number <= len(options):
            return options[number - 1]
        raise RepairError(f"choose a number from 1 to {len(options)}")
    lowered = text.casefold()
    exact = [opt for opt in options if str(opt.get("label") or "").casefold() == lowered]
    if len(exact) == 1:
        return exact[0]
    partial = [opt for opt in options if lowered in str(opt.get("label") or "").casefold()]
    if len(partial) == 1:
        return partial[0]
    raise RepairError("that choice does not match an option; use the option number")


def answer(
    session_id: str,
    choice: Any,
    *,
    workspace: str | Path = ".",
    manuals: Optional[Manuals] = None,
) -> Dict[str, Any]:
    """Answer the current question and return the next question or the plan."""
    root = Path(workspace).expanduser()
    with _lock:
        sessions = _load_sessions(root)
        session = _find_session(sessions, session_id)
        tree_name = str(session.get("tree") or "")
        if session.get("status") != "question" or not tree_name or tree_name not in TREES:
            raise RepairError("this repair session has no open question; start a new repair or show the result")
        node_id = str(session.get("node") or "")
        nodes = TREES[tree_name]["nodes"]
        if node_id not in nodes:
            raise RepairError("this repair session has an unknown question; start a new repair")
        option = _select_option(nodes[node_id], choice)
        result = _advance(
            root,
            session,
            tree_name,
            option,
            manuals=manuals,
        )
        _save_sessions(root, sessions)
    return result


def show(session_id: str, *, workspace: str | Path = ".") -> Dict[str, Any]:
    """Return the saved state and latest question/plan for one session."""
    root = Path(workspace).expanduser()
    with _lock:
        session = _find_session(_load_sessions(root), session_id)
    out = {"ok": True, "session_id": session["id"], "status": session.get("status")}
    if session.get("status") == "question" and session.get("tree") in TREES:
        out.update(_question_payload(session["tree"], str(session.get("node") or "")))
    else:
        out.update(session.get("result") or {})
    out["item"] = session.get("item", "")
    out["symptom"] = session.get("symptom", "")
    out["photo"] = session.get("photo")
    return out


def list_sessions(*, workspace: str | Path = ".") -> List[Dict[str, Any]]:
    """Return saved sessions, newest first, without large result text."""
    root = Path(workspace).expanduser()
    with _lock:
        rows = _load_sessions(root)
    out = []
    for row in rows:
        out.append(
            {
                "session_id": row.get("id", ""),
                "item": row.get("item", ""),
                "symptom": row.get("symptom", ""),
                "tree": row.get("tree", ""),
                "status": row.get("status", ""),
                "updated": row.get("updated", ""),
                "photo": bool(row.get("photo")),
            }
        )
    return out


def close(session_id: str, *, workspace: str | Path = ".") -> Dict[str, Any]:
    """Mark one session closed.  The saved record is kept."""
    root = Path(workspace).expanduser()
    with _lock:
        sessions = _load_sessions(root)
        session = _find_session(sessions, session_id)
        session["status"] = "closed"
        session["updated"] = utc_stamp()
        _save_sessions(root, sessions)
    return {"ok": True, "session_id": session["id"], "status": "closed"}


# ---------------------------------------------------------------------------
# plain-language text output
# ---------------------------------------------------------------------------
def format_result(result: Mapping[str, Any]) -> str:
    lines: List[str] = []
    if result.get("stop"):
        lines.append("STOP AND GET HELP")
        lines.append("")
        if result.get("reason"):
            lines.append(str(result["reason"]))
            lines.append("")
        help_lines = list(result.get("help") or [])
        if help_lines:
            lines.append("Do this now:")
            for item in help_lines:
                lines.append(f"  - {item}")
            lines.append("")
        lines.append("No repair steps are given because this repair is not safe to do yourself.")
        _append_scavenging(lines, result)
        return "\n".join(lines).rstrip() + "\n"
    if result.get("outside_scope"):
        lines.append("OUTSIDE MY SAFE REPAIR SCOPE")
        lines.append("")
        lines.append(str(result.get("reason") or ""))
        for item in result.get("help") or []:
            lines.append(f"  - {item}")
        _append_scavenging(lines, result)
        return "\n".join(lines).rstrip() + "\n"
    if result.get("status") == "question" or result.get("question"):
        if result.get("session_id"):
            lines.append(f"Repair {result['session_id']} for: {result.get('item', '')}")
        lines.append("")
        lines.append(str(result.get("question") or ""))
        for option in result.get("options") or []:
            lines.append(f"  {option.get('number')}. {option.get('label')}")
        lines.append("")
        lines.append(
            f"Answer with: offgrid repair answer {result.get('session_id', 'SESSION')} NUMBER"
        )
        return "\n".join(lines).rstrip() + "\n"
    lines.append(f"Repair plan for: {result.get('item', '')}")
    if result.get("diagnosis"):
        lines.append(f"Likely problem: {result['diagnosis']}")
    if result.get("summary"):
        lines.append(str(result["summary"]))
    note = result.get("photo_note")
    if note:
        lines.append("")
        lines.append(f"Photo: {note}")
    stops = list(result.get("safety_stops") or [])
    if stops:
        lines.append("")
        lines.append("Stop and get help if:")
        for item in stops:
            lines.append(f"  - {item}")
    tools = list(result.get("tools") or [])
    lines.append("")
    lines.append("Tools: " + (", ".join(tools) if tools else "none listed"))
    parts = list(result.get("parts") or [])
    lines.append("Parts: " + (", ".join(parts) if parts else "none listed"))
    steps = list(result.get("steps") or [])
    if steps:
        lines.append("")
        lines.append("Steps:")
        for step in steps:
            label = ""
            if step.get("safety_stop"):
                label = " [safety stop: read first]" if step.get("kind") == "safety" else " [stop if unsure]"
            lines.append(f"  {step.get('number')}. {step.get('text')}{label}")
    lines.append("")
    citations = list(result.get("citations") or [])
    if citations:
        lines.append("From your saved manuals:")
        for cite in citations:
            where = cite.get("citation") or cite.get("title", "")
            lines.append(f"  - {where}")
            if cite.get("snippet"):
                lines.append(f"    \"{cite['snippet']}\"")
    else:
        lines.append("From your saved manuals: " + str(result.get("citation_note") or NO_MANUAL_NOTE))
    _append_scavenging(lines, result)
    lines.append("")
    lines.append(
        "This is a simple first plan, not a full service manual. Use your product manual for exact torque, parts, and procedures."
    )
    return "\n".join(lines).rstrip() + "\n"


def _append_scavenging(lines: List[str], result: Mapping[str, Any]) -> None:
    """Append scavenging options, recycling guidance and provenance."""
    options = list(result.get("scavenging_options") or [])
    if options:
        lines.append("")
        lines.extend(format_options(options))
    guidance = result.get("recycling")
    if isinstance(guidance, Mapping):
        lines.append("")
        lines.append("Recycling guidance:")
        local = guidance.get("local_rules")
        if isinstance(local, Mapping) and local.get("note"):
            lines.append(f"  Local rules: {local['note']}")
            for question in local.get("questions") or []:
                lines.append(f"    Ask: {question}")
        for label, key in (
            ("Sorting", "sorting"),
            ("Decontamination", "decontamination"),
            ("When disposal is the correct answer", "disposal_is_correct"),
        ):
            rows = list(guidance.get(key) or [])
            if rows:
                lines.append(f"  {label}:")
                for row in rows:
                    lines.append(f"    - {row}")
    provenance = result.get("provenance")
    if isinstance(provenance, Mapping):
        hazard_ids = list(provenance.get("hazard_ids") or [])
        if hazard_ids:
            lines.append("  Hazard topics found: " + ", ".join(str(x) for x in hazard_ids))
        lines.append(f"  Hazard ruleset: {provenance.get('ruleset', '')}")
        for source in provenance.get("sources") or []:
            if isinstance(source, Mapping):
                lines.append(
                    f"  Hazard source: {source.get('publisher')}, {source.get('title')} "
                    f"({source.get('url')})"
                )


# ---------------------------------------------------------------------------
# CLI integration (the main cli.py registers this parser)
# ---------------------------------------------------------------------------
def add_arguments(parser: Any) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        default="start",
        choices=["start", "answer", "show", "list", "close"],
        help="start: begin a repair, answer: answer a question, show: show a session, list: list sessions, close: close a session",
    )
    parser.add_argument("session", nargs="?", default="", help="repair session id")
    parser.add_argument("choice", nargs="?", default="", help="answer: option number or label")
    parser.add_argument("--item", default="", help="what is broken, e.g. 'kitchen chair'")
    parser.add_argument("--symptom", default="", help="what it is doing, e.g. 'leg wobbles'")
    parser.add_argument(
        "--category",
        default="",
        help="optional: bicycle, furniture, textile, lamp, plumbing",
    )
    parser.add_argument(
        "--photo",
        default="",
        help="local photo path saved as a reference only (OffGrid does not analyze images)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument(
        "--yes", action="store_true", help="close without a prompt (kept for consistency)"
    )


def handle_cli(args: Any) -> int:
    import json

    workspace = getattr(args, "workspace", ".") or "."
    action = getattr(args, "action", "start") or "start"
    as_json = bool(getattr(args, "json", False))
    try:
        if action == "start":
            result = start(
                getattr(args, "item", "") or "",
                getattr(args, "symptom", "") or "",
                category=getattr(args, "category", "") or "",
                photo=getattr(args, "photo", "") or "",
                workspace=workspace,
            )
        elif action == "answer":
            result = answer(
                getattr(args, "session", "") or "",
                getattr(args, "choice", "") or "",
                workspace=workspace,
            )
        elif action == "show":
            result = show(getattr(args, "session", "") or "", workspace=workspace)
        elif action == "list":
            rows = list_sessions(workspace=workspace)
            if as_json:
                print(json.dumps({"ok": True, "sessions": rows}, indent=2))
                return 0
            if not rows:
                print("No repair sessions saved yet.")
                return 0
            for row in rows:
                print(
                    f"{row['session_id']}  [{row['status']}]  {row['item']} — {row['symptom']}"
                )
            return 0
        elif action == "close":
            session_id = getattr(args, "session", "") or ""
            if not session_id:
                raise RepairError("choose a repair session id from the list")
            result = close(session_id, workspace=workspace)
        else:
            raise RepairError("unknown repair action")
    except RepairError as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"Repair: {exc}")
        return 2
    if as_json:
        print(json.dumps(result, indent=2))
        return 0
    if result.get("status") == "closed":
        print(f"Repair session {result['session_id']} is closed. The record is kept.")
        return 0
    print(format_result(result), end="")
    return 0
