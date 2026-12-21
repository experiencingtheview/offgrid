"""Hazard explanations with a why, recognition signs, safe steps, and a stop line.

Each card names an official public source and the date the source link was
checked (2026-12-21). OffGrid does not fetch these pages at runtime and does
not replace local law, a qualified professional, or emergency services.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

CHECKED_ON = "2026-12-21"

SAFETY_CARDS: Dict[str, Dict[str, Any]] = {
    "propane": {
        "id": "propane",
        "title": "Propane and other fuel gas",
        "why": "Propane is heavier than air, can collect in low places, and can ignite or explode near a spark or flame. A leak can also replace air and cause suffocation.",
        "recognize": [
            "Rotten-egg smell, hissing sound, or visible frost or damage at a hose or fitting",
            "Headache, dizziness, or nausea in a closed space",
            "Gas alarm sounding or a pilot light that will not stay lit",
        ],
        "safe_procedure": [
            "Do not touch electrical switches, light matches, or start any engine.",
            "Leave the area and move people and animals to fresh air.",
            "If it is safe, shut the tank valve from outside. Ask the propane supplier or fire service for help.",
            "For a suspected leak or fire, call your local emergency number from a safe place.",
        ],
        "stop_line": "STOP AND GET HELP: for leaks, damaged tanks or hoses, or any repair to a fixed propane system, keep back and call a qualified propane technician or your local fire service. Do not test fittings with a flame.",
        "sources": [
            {
                "authority": "NFPA",
                "title": "NFPA 58, Liquefied Petroleum Gas Code (current edition 2024)",
                "url": "https://www.nfpa.org/58",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "Oregon OSHA",
                "title": "Liquefied petroleum gases safety topic",
                "url": "https://osha.oregon.gov/Pages/topics/liquefied-petroleum-gases.aspx",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "fuel_storage": {
        "id": "fuel_storage",
        "title": "Stored fuel, propane, and generator exhaust",
        "why": "Propane, gasoline, diesel, and kerosene can catch fire or explode. Fuel-burning engines and heaters also make carbon monoxide, an invisible gas that can kill.",
        "recognize": [
            "Fuel smell, leaking hose or fitting, or a damaged or rusty tank",
            "A generator, heater, or engine running near a door, window, or vent",
            "Headache, dizziness, or nausea in a closed space near fuel-burning equipment",
        ],
        "safe_procedure": [
            "Keep flames, sparks, and smoking away from fuel and fuel vapors.",
            "Run generators and fuel-burning heaters outdoors only, away from openings and vents.",
            "Do not store fuel inside living space or near a heat source. Follow local rules.",
            "For a leak or suspected carbon monoxide exposure, move to fresh air and call your local emergency number.",
        ],
        "stop_line": "STOP AND GET HELP: for a fuel leak, damaged tank or hose, or anyone sick near fuel-burning equipment, move to fresh air and call your local emergency number. Do not repair a fixed fuel system yourself; call a qualified technician.",
        "sources": [
            {
                "authority": "NFPA",
                "title": "NFPA 58, Liquefied Petroleum Gas Code (current edition 2024)",
                "url": "https://www.nfpa.org/58",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "CDC",
                "title": "Carbon Monoxide (CO) Poisoning Basics",
                "url": "https://www.cdc.gov/carbon-monoxide/about/index.html",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "Oregon OSHA",
                "title": "Liquefied petroleum gases safety topic",
                "url": "https://osha.oregon.gov/Pages/topics/liquefied-petroleum-gases.aspx",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "carbon_monoxide": {
        "id": "carbon_monoxide",
        "title": "Carbon monoxide (CO)",
        "why": "Carbon monoxide is an invisible, odorless gas made when fuel burns. It can build up indoors and poison people and animals without warning.",
        "recognize": [
            "Headache, dizziness, weakness, nausea, vomiting, sleepiness, or confusion",
            "People or pets get sick only in one space or get better after going outside",
            "A fuel-burning stove, heater, generator, or engine is running nearby",
        ],
        "safe_procedure": [
            "Get everyone into fresh air and then call your local emergency number.",
            "Do not go back inside until emergency staff say it is safe.",
            "Run generators and fuel-burning equipment outdoors only, away from doors, windows, and vents.",
            "Test and replace CO alarms as the maker instructs.",
        ],
        "stop_line": "STOP AND GET HELP: if anyone is confused, sleepy, vomiting, or has passed out, treat it as an emergency. Move them to fresh air and call your local emergency number.",
        "sources": [
            {
                "authority": "CDC",
                "title": "Carbon Monoxide (CO) Poisoning Basics",
                "url": "https://www.cdc.gov/carbon-monoxide/about/index.html",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "U.S. Consumer Product Safety Commission",
                "title": "Carbon Monoxide Information Center",
                "url": "https://www.cpsc.gov/Safety-Education/Safety-Education-Centers/Carbon-Monoxide-Information-Center",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "electrical": {
        "id": "electrical",
        "title": "Electrical and battery power",
        "why": "Live electricity can shock, burn, or start a fire. Batteries can supply high current even when the main power is off, and low-voltage arcs can still burn skin or ignite clothing.",
        "recognize": [
            "Exposed wires, missing covers, burn marks, or a hot or buzzing device",
            "Wet hands, wet floor, or damaged insulation near power",
            "A battery that is swollen, leaking, hot, or giving off a smell",
        ],
        "safe_procedure": [
            "Do not touch a person who is still in contact with live electricity. Turn power off at a safe point first.",
            "Keep water away from electrical parts and do not bypass a fuse or breaker.",
            "Use a qualified electrician for mains wiring, panel work, and fixed battery installations.",
            "For a battery fire, get away and call your local emergency number.",
        ],
        "stop_line": "STOP AND GET HELP: do not open a mains panel, work on live wires, or touch a swollen or leaking battery. Ask a qualified electrician or the battery maker.",
        "sources": [
            {
                "authority": "OSHA",
                "title": "Electrical safety and health topics",
                "url": "https://www.osha.gov/electrical",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "falls": {
        "id": "falls",
        "title": "Roof, ladder, and fall hazards",
        "why": "Falls from a roof or ladder can cause serious injury or death. Wet, mossy, or sloped surfaces make a small slip much worse.",
        "recognize": [
            "Roof work, a ladder, or reaching above your shoulders",
            "Wet, windy, icy, or dark conditions",
            "No stable footing and no second person nearby",
        ],
        "safe_procedure": [
            "Stay off the roof when it is wet, icy, or windy.",
            "Use a stable ladder on firm level ground and keep three points of contact.",
            "Ask a helper to hold the ladder and keep the area clear.",
            "Hire a qualified person for roof repairs or any work near power lines.",
        ],
        "stop_line": "STOP AND GET HELP: do not go on a roof alone, in bad weather, or near power lines. Stay on the ground and call a qualified person. For a fall emergency, call your local emergency number.",
        "sources": [
            {
                "authority": "OSHA",
                "title": "Fall Protection overview",
                "url": "https://www.osha.gov/fall-protection",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "rainwater": {
        "id": "rainwater",
        "title": "Harvested rainwater and stored water",
        "why": "Rainwater can carry germs, bird and animal waste, and chemicals from the roof. Stored water can also grow algae or mosquitos, and a full tank can be heavy or tip over.",
        "recognize": [
            "Water used for drinking, cooking, bathing, or on food plants",
            "Dirty roof, gutters, or screens; visible algae; bad smell",
            "Standing water with mosquito larvae; a tank that moves or bulges when full",
        ],
        "safe_procedure": [
            "Use rainwater for plants and washing only unless you test and treat it.",
            "Keep gutters and screens clean and keep a first-flush diverter in use.",
            "Ask your local health department about testing and treatment for drinking water.",
            "Support and secure the tank and route overflow away from the foundation.",
        ],
        "stop_line": "STOP AND GET HELP: do not drink untreated rainwater. If you plan to drink, cook, or bathe with it, test and treat it with advice from your local health department. If someone is sick after drinking it, call your local emergency number.",
        "sources": [
            {
                "authority": "CDC",
                "title": "Collecting Rainwater and Your Health: An Overview",
                "url": "https://www.cdc.gov/drinking-water/about/collecting-rainwater-and-your-health-an-overview.html",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "U.S. EPA",
                "title": "Soak Up the Rain: Rain Barrels",
                "url": "https://www.epa.gov/soakuptherain/soak-rain-rain-barrels",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "salvage": {
        "id": "salvage",
        "title": "Salvage and scrap handling",
        "why": "Salvaged parts can have sharp edges, heavy weights, leftover fuel or chemicals, asbestos, or hidden electrical charge. Traffic and unstable piles cause serious injuries.",
        "recognize": [
            "Torn metal, glass, needles, or unknown powders or liquids",
            "Parts holding a spring, pressure, fuel, or a battery",
            "Working beside a road, in a bin, or on a pile that can shift",
        ],
        "safe_procedure": [
            "Ask the site owner or staff where you may go and what you may take. Follow their rules.",
            "Wear cut-resistant gloves, eye protection, and sturdy shoes. Lift with help or a cart.",
            "Do not open sealed containers or take unknown liquids or pressurized parts.",
            "Wash hands and change clothes before eating.",
        ],
        "stop_line": "STOP AND GET HELP: never enter a closed site, climb into a bin, or cut open a sealed or pressurized part. If you find asbestos, chemicals, or a suspected explosive, keep back and tell the site owner or your local emergency number.",
        "sources": [
            {
                "authority": "OSHA",
                "title": "Electrical safety and health topics (hidden energy and battery hazards)",
                "url": "https://www.osha.gov/electrical",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "community_watch": {
        "id": "community_watch",
        "title": "Community alerts and personal safety",
        "why": "Neighborhood alerts can help people stay aware, but they can also spread fear, expose a neighbor's location, or put someone in danger if people confront a stranger.",
        "recognize": [
            "A message that asks you to confront or follow someone",
            "A request to share a camera feed, image, or plate number",
            "A pattern with no clear source or a claim that everyone is in danger",
        ],
        "safe_procedure": [
            "Share patterns and counts only, not camera feeds, faces, or exact home locations.",
            "For a crime in progress or danger to life, call your local emergency number.",
            "Report suspicious activity to local police or a trusted neighbor group; do not confront anyone.",
            "Check a claim before you share it and respect a neighbor's opt-out.",
        ],
        "stop_line": "STOP AND GET HELP: do not confront a stranger, share camera feeds, or post someone's location. For danger now, call your local emergency number.",
        "sources": [
            {
                "authority": "Ready.gov",
                "title": "Make A Plan: emergency alerts and warnings",
                "url": "https://www.ready.gov/plan",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "boot_usb": {
        "id": "boot_usb",
        "title": "Booting a computer from USB or disc",
        "why": "Changing the boot order can start the wrong drive or erase a disk if you pick an install option on a computer with data you still need.",
        "recognize": [
            "You are about to change the boot menu or BIOS/UEFI settings",
            "The computer holds files, photos, or keys that are not backed up",
            "You are unsure which drive is the USB stick and which is the internal disk",
        ],
        "safe_procedure": [
            "Back up the computer first or remove any disk with data you cannot lose.",
            "Use a trusted live operating system from the maker or a known project.",
            "Choose the one-time boot menu and pick the USB entry, not an install or format choice.",
            "Take the USB out before normal shutdown if the tool asks.",
        ],
        "stop_line": "STOP AND GET HELP: if you cannot tell the internal disk from the USB stick, or the machine holds data that is not backed up, stop. Ask someone who has done it before, and do not choose any erase or install option.",
        "sources": [
            {
                "authority": "NIST",
                "title": "SP 800-88 Rev. 2, Guidelines for Media Sanitization (media handling)",
                "url": "https://csrc.nist.gov/pubs/sp/800/88/r2/final",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "radio": {
        "id": "radio",
        "title": "Radio bulletins and emergency calls",
        "why": "A radio or mesh bulletin reaches only people listening on that network. It is not an emergency dispatch service.",
        "recognize": [
            "A medical emergency, fire, crime in progress, or someone missing",
            "A message with a name, phone number, or medical detail that should stay private",
            "A message that is too long for the radio or repeats an unconfirmed rumor",
        ],
        "safe_procedure": [
            "Call your local emergency number first in an emergency. Use the radio to tell neighbors what you safely can.",
            "Keep messages short and free of private details unless the person agrees.",
            "Label the source and time of road, water, and help updates; remove expired items.",
            "Keep an emergency plan and check on a neighbor when it is safe.",
        ],
        "stop_line": "STOP AND GET HELP: a mesh bulletin never replaces an emergency call. For danger to life, call your local emergency number. Do not publish someone's private details or exact location on a shared channel.",
        "sources": [
            {
                "authority": "Ready.gov",
                "title": "Make A Plan: emergency alerts and warnings",
                "url": "https://www.ready.gov/plan",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "mentoring": {
        "id": "mentoring",
        "title": "Learning practical skills with a mentor",
        "why": "A learner can copy a confident mistake. Hands-on practice with tools, fuel, water, or power can cause injury if nobody checks the setup.",
        "recognize": [
            "The task involves live power, fuel, flame, a vehicle jack, a roof, or a power tool",
            "The learner has not shown the safe setup and stop steps",
            "Nobody is watching, or the right safety gear is missing",
        ],
        "safe_procedure": [
            "Read the hazard card together and have the learner repeat the stop line.",
            "Show the safe setup, then watch the learner do it with a stop signal.",
            "Use the right safety gear, keep a first-aid kit nearby, and stay within the law.",
            "Sign off only when the learner can explain and show the safe step.",
        ],
        "stop_line": "STOP AND GET HELP: do not sign off on live power, fuel, flame, lifting, or roof work until a qualified person checks the setup. If someone is hurt, call your local emergency number.",
        "sources": [
            {
                "authority": "OSHA",
                "title": "Electrical safety and health topics",
                "url": "https://www.osha.gov/electrical",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "OSHA",
                "title": "Fall Protection overview",
                "url": "https://www.osha.gov/fall-protection",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "legacy": {
        "id": "legacy",
        "title": "Estate and data handover",
        "why": "If instructions are not written down and stored safely, trusted people may not find data, passwords, or wishes in time. Handing over a device can also expose private data.",
        "recognize": [
            "A plan is stored in only one place or only one person knows it exists",
            "The plan includes passwords or unencrypted private notes",
            "Nobody has tested the backup or restore steps",
        ],
        "safe_procedure": [
            "Tell one or two trusted people where the plan and backup are, and what they are allowed to do.",
            "Keep the plan in a local private file and an encrypted backup kept separately.",
            "Before handing over a device, copy what you need, then follow a data sanitization guide for the rest.",
            "Review the plan when people, keys, or devices change.",
        ],
        "stop_line": "STOP AND GET HELP: this is not a will, advance directive, or medical order. Have a qualified local professional check legal and medical wishes, and tell trusted people where the plan is kept. In an emergency, call your local emergency number.",
        "sources": [
            {
                "authority": "NIST",
                "title": "SP 800-88 Rev. 2, Guidelines for Media Sanitization",
                "url": "https://csrc.nist.gov/pubs/sp/800/88/r2/final",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "Ready.gov",
                "title": "Make A Plan: emergency communications",
                "url": "https://www.ready.gov/plan",
                "checked_on": CHECKED_ON,
            },
        ],
    },
}

CARD_ALIASES = {
    "fuel": "propane",
    "co": "carbon_monoxide",
    "roof": "falls",
    "water": "rainwater",
    "watch": "community_watch",
    "usb": "boot_usb",
    "blackout": "radio",
    "maintenance": "electrical",
    "mentor": "mentoring",
    "apprentice": "mentoring",
}


def card_ids() -> List[str]:
    return sorted(SAFETY_CARDS)


def get_card(card_id: Any) -> Dict[str, Any]:
    key = str(card_id or "").strip().lower()
    key = CARD_ALIASES.get(key, key)
    if key not in SAFETY_CARDS:
        raise ValueError(f"unknown safety card {card_id!r}; choose one of: {', '.join(card_ids())}")
    return SAFETY_CARDS[key]


def format_card(card: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Safety: {card['title']}",
        f"  Why it matters: {card['why']}",
        "  Signs to recognize:",
    ]
    for item in card["recognize"]:
        lines.append(f"    - {item}")
    lines.append("  Safe steps:")
    for step in card["safe_procedure"]:
        lines.append(f"    - {step}")
    lines.append(f"  {card['stop_line']}")
    lines.append("  Sources (checked %s by OffGrid; pages are not fetched at runtime):" % CHECKED_ON)
    for source in card["sources"]:
        lines.append(f"    - {source['authority']}: {source['title']} - {source['url']}")
    return lines
