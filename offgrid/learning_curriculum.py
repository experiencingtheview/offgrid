"""Curriculum ladder and verified content extension for the OffGrid Learning Center.

Every starter topic sits on one ladder level:

* Level 0 - First win: zero experience, a 5-minute start and one safe quick win.
* Level 1 - Beginner: core habits with guided practice.
* Level 2 - Intermediate: combine skills, handle harder cases, spot mistakes.
* Level 3 - Advanced / Well-versed: plan, teach back and run a real drill or project.

Each level records clear prerequisites, a level goal, hands-on practice, a
check for understanding, a real-world project or drill, a visible payoff, two
spaced-review prompts and a next step.  The extra lesson bank in
``learning_data_a`` to ``learning_data_d`` carries the same schema as the
curated bank in ``learning_content`` and keeps the center usable offline with
no model, account, key or network.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from . import learning_data_a as _batch_a
from . import learning_data_b as _batch_b
from . import learning_data_c as _batch_c
from . import learning_data_d as _batch_d
from . import learning_recycling_data as _batch_r
from . import learning_survival_data as _batch_s

LADDER_STAGES: List[Dict[str, Any]] = [
    {
        "level": 0,
        "id": "first-win",
        "name": "Level 0: First win",
        "summary": "Zero experience. A 5-minute start with one safe quick win.",
    },
    {
        "level": 1,
        "id": "beginner",
        "name": "Level 1: Beginner",
        "summary": "Core habits with guided practice and simple checks.",
    },
    {
        "level": 2,
        "id": "intermediate",
        "name": "Level 2: Intermediate",
        "summary": "Combine skills, handle harder cases and spot mistakes.",
    },
    {
        "level": 3,
        "id": "advanced",
        "name": "Level 3: Advanced / Well-versed",
        "summary": "Plan, teach back and run a real drill or project with a safety margin.",
    },
]

# Domains where a mistake can hurt someone.  These get the strictest content
# standard: conservative guidance, no procedures beyond safe beginner scope and
# an explicit stop-and-get-help line on every topic.
SAFETY_CRITICAL_DOMAINS = (
    "first_aid",
    "electrical",
    "fire",
    "survival",
    "mechanical",
    "water",
    "food",
)

STOP_AND_GET_HELP = (
    "Stop and get help from a qualified professional or local emergency "
    "service if anything is outside this lesson's safe beginner scope."
)

PROVENANCE_STANDARD = "traceable-source"
CUSTOM_STANDARD = "general-guidance"

_BATCHES = (_batch_a, _batch_b, _batch_c, _batch_d, _batch_r, _batch_s)


def _cur(
    stage: int,
    prereqs: Sequence[str],
    goal: str,
    practice: str,
    check: str,
    project: str,
    payoff: str,
    reviews: Sequence[str],
    next_step: str,
) -> Dict[str, Any]:
    return {
        "stage": int(stage),
        "prerequisites": list(prereqs),
        "level_goal": goal,
        "practice": practice,
        "check": check,
        "project": project,
        "payoff": payoff,
        "review_prompts": list(reviews),
        "next_step": next_step,
    }


_EXISTING_CURRICULUM: Dict[str, Dict[str, Any]] = {
    "coding-first-steps": _cur(
        0, [], "Split a small task into input, action and output.",
        "Write a three-line reminder script on paper and in a file.",
        "Name the input and the output of your script.",
        "Build a tiny offline chore reminder and run it once with a real example.",
        "You can turn one small task into a small program you can test.",
        ["What are the three parts of a small program?", "Why test one piece before adding more?"],
        "Next: Debugging with evidence, because real programs break.",
    ),
    "coding-debugging": _cur(
        1, ["coding-first-steps"], "Reproduce a bug and change only one thing at a time.",
        "Reproduce one failing input and copy the exact error message.",
        "Find the smallest input that makes the bug happen again.",
        "Fix one real bug in a small script and add a note so it stays fixed.",
        "You can find a bug with evidence instead of guessing.",
        ["What three facts belong in a debugging note?", "Why change one thing at a time?"],
        "Next: Functions and quick tests, so fixes do not break old behavior.",
    ),
    "coding-functions-tests": _cur(
        2, ["coding-first-steps"], "Turn repeated steps into one small tested function.",
        "Write one function and add a normal check and an edge check.",
        "Name one edge case for your function and explain the expected result.",
        "Refactor one repeated block into a tested function and run the checks.",
        "You can write a small function and prove it works on normal and edge inputs.",
        ["What makes a good function name and job?", "What is an edge case?"],
        "Next: Version control, then the Level 3 local automation project.",
    ),
    "coding-version-control": _cur(
        1, ["coding-first-steps"], "Keep a known-good copy and review each change.",
        "Make one change, compare the diff and write how to undo it.",
        "Explain what a diff shows and when to make a commit.",
        "Put a small project under version control and make two focused commits.",
        "You can make a risky edit and return to a working version safely.",
        ["Where do you save a restore point before an edit?", "What does a commit record?"],
        "Next: Functions and tests, or debugging with a safe undo path.",
    ),
    "survival-priorities": _cur(
        0, [], "Stop, avoid new danger and rank safety before travel.",
        "Write a stop-and-check card for a group outing.",
        "Name the first priority when someone is hurt far from help.",
        "Make a one-page group priority card and share it before the next walk.",
        "You can stop a stressful moment and choose the safest first step.",
        ["What must come before travel and signaling?", "Why stay visible instead of walking at random?"],
        "Next: Safe signaling, then exposure protection and a daylight drill.",
    ),
    "survival-signaling": _cur(
        1, ["survival-priorities"], "Send repeated signals from a safe visible spot.",
        "Plan a bright-contrast signal spot and a short whistle pattern.",
        "Describe three short blasts, three long and three short.",
        "Set up a safe signal station at home and practice a short pattern with a friend.",
        "You can make yourself easier to find without taking a risky climb.",
        ["Why signal in short repeated bursts?", "What makes a signal easy for rescuers to notice?"],
        "Next: Exposure protection, then the daylight group drill.",
    ),
    "water-purification": _cur(
        0, [], "Treat unknown water as unsafe until it is properly treated.",
        "List clean and dirty containers and write your treatment plan.",
        "Name the safe assumption for a clear bottle from an unknown source.",
        "Label one clean water container and write a household water safety card.",
        "You can make a safe drinking-water decision without guessing.",
        ["Why can clear water still be unsafe?", "Why keep clean and dirty containers apart?"],
        "Next: Boil and disinfect unknown water with official guidance.",
    ),
    "survival-shelter": _cur(
        0, [], "Choose safe ground, block weather and insulate from the ground.",
        "Check a planned shelter spot for overhead hazards and drainage.",
        "Name the safe shelter priorities in order.",
        "Make a small shelter plan card for wind, rain and cold ground.",
        "You can pick a safer shelter spot and keep ventilation in mind.",
        ["Why insulate from the ground?", "Why never burn fuel in a closed shelter?"],
        "Next: Safe heating and carbon monoxide, then indoor emergency shelter.",
    ),
    "fire-safety": _cur(
        0, [], "Check clearance, rules and an exit before any flame.",
        "Write a before-flame checklist for your home or yard.",
        "Name what must be ready before lighting a small fire.",
        "Make a before-flame card and check your smoke alarm test button.",
        "You can decide whether a flame is safe before it is lit.",
        ["What belongs far away from any flame?", "Why stay until a fire is cold?"],
        "Next: Safe cooking habits, then smoke alarms and extinguisher limits.",
    ),
    "first-aid-basics": _cur(
        0, [], "Check danger, call for help and apply firm direct pressure.",
        "Write local emergency numbers and a calm call script on a card.",
        "Say the first three actions for a bleeding arm.",
        "Make an emergency first aid card and put it near your phone.",
        "You can start the first safe minutes while professional help is coming.",
        ["Why check the scene before helping?", "What is direct pressure?"],
        "Next: Bleeding and wound care with a barrier and dispatcher guidance.",
    ),
    "scavenging-safe-salvage": _cur(
        0, [], "Ask permission, inspect and refuse unknown hazards.",
        "List safe items and do-not-touch items on a mock salvage walk.",
        "Name two items you should never open or move.",
        "Make a permission and safety checklist for one real clean-out with the owner.",
        "You can sort useful scrap without touching hidden hazards.",
        ["Why wear eye and hand protection for salvage?", "What do you do with an unlabeled container?"],
        "Next: Sorting salvaged materials, then rescuing safe tools and fasteners.",
    ),
    "scavenging-material-sorting": _cur(
        1, ["scavenging-safe-salvage"], "Group salvage by material and condition.",
        "Sort a small pile into wood, metal, fasteners, fabric and wire.",
        "Explain why bent or cracked fasteners stay out of critical repairs.",
        "Set up labeled dry bins for one shelf of salvaged parts.",
        "You can turn a mixed pile into a labeled, trustworthy parts shelf.",
        ["Why label every container?", "What condition check removes a part from use?"],
        "Next: Rescue reusable tools and fasteners, then an upcycling project.",
    ),
    "mechanical-tool-safety": _cur(
        0, [], "Use the right tool, secure the work and protect your eyes.",
        "Inspect each tool in your kit for cracks and burrs.",
        "Name the first step when a tool handle is cracked.",
        "Give your tool kit a safety check and keep eye protection with it.",
        "You can set up a small hand-tool task with fewer injury risks.",
        ["Why secure the workpiece?", "Which hand tool fits a hex bolt?"],
        "Next: Fasteners and threads, then bicycle checks.",
    ),
    "mechanical-bicycle": _cur(
        2, ["mechanical-tool-safety"], "Check brakes, tyres, steering and bolts before a ride.",
        "Do a full walk-around on a bicycle and test it slowly in a safe place.",
        "Name the checks that must pass before you ride.",
        "Run a written bicycle safety check and log the result.",
        "You can reject an unsafe bicycle and test a safe one before traffic.",
        ["Why check brakes and wheels first?", "When do you walk a bike instead of riding?"],
        "Next: Diagnose simple mechanical faults and know when to stop.",
    ),
    "mechanical-fasteners": _cur(
        1, ["mechanical-tool-safety"], "Match thread and size, then tighten snugly with the right tool.",
        "Match five bolts and nuts by hand and feel for a smooth fit.",
        "How do you test whether a bolt and nut belong together?",
        "Sort a small fastener jar by size and thread and label it.",
        "You can join parts without stripping threads or over-tightening.",
        ["What happens when a thread is cross-threaded?", "Why is a longer wrench not always safer?"],
        "Next: Bicycle checks, then simple fault diagnosis.",
    ),
    "electrical-safety": _cur(
        0, [], "Recognize the mains boundary and keep practice low-voltage.",
        "Draw a card listing tasks for a qualified electrician.",
        "Why is a wall switch not proof that wiring is safe?",
        "Make an electrical safety boundary card for your home.",
        "You can spot a mains hazard and keep untrained hands away.",
        ["What do you do with a damaged mains cord?", "What is safe for a beginner to handle?"],
        "Next: Using a multimeter safely on low-voltage circuits.",
    ),
    "electrical-multimeter": _cur(
        1, ["electrical-safety"], "Set the right range, check leads and verify on a known source.",
        "Test a meter on a known low-voltage battery before measuring.",
        "Why can a meter show zero on a live circuit?",
        "Write a one-page multimeter checklist for low-voltage projects.",
        "You can trust a meter reading because you checked the meter first.",
        ["What three things do you check before measuring?", "What is a false zero reading?"],
        "Next: Build and measure low-voltage circuits with fuses.",
    ),
    "energy-battery-basics": _cur(
        0, [], "Match voltage and chemistry and use the correct charger and fuse.",
        "Find the correct charger and fuse for one battery pack.",
        "What do heat, swelling or leaks tell you about a battery?",
        "Set up a cool, dry charging spot with a written stop rule.",
        "You can charge and store small batteries with clear stop signs.",
        ["Why use only the specified charger?", "What does a fuse protect?"],
        "Next: A small solar power budget, then fuses and charge controllers.",
    ),
    "energy-solar-basics": _cur(
        1, ["energy-battery-basics"], "Estimate daily watt-hours before choosing panels and batteries.",
        "List three loads and their daily watt-hours.",
        "Why add a margin for cloudy days and losses?",
        "Write a small solar power budget for one phone and one radio.",
        "You can size a small solar plan from needs instead of guesswork.",
        ["What unit measures daily energy use?", "Why cover a panel before handling wires?"],
        "Next: Charge controllers, fuses and safe wiring.",
    ),
    "agriculture-soil-basics": _cur(
        0, [], "Read soil texture, drainage and organic matter before planting.",
        "Squeeze moist soil, check drainage and look for soil life.",
        "What does pH tell you about soil?",
        "Check one garden bed and write a simple soil improvement plan.",
        "You can judge a patch of soil and improve it without guessing.",
        ["Why is drainage important for roots?", "How do compost and mulch help soil?"],
        "Next: Start seeds in clean trays and build compost.",
    ),
    "agriculture-seed-starting": _cur(
        1, ["agriculture-soil-basics"], "Start seeds with clean trays, gentle moisture, light and labels.",
        "Plant two seeds in a clean container, label the date and water gently.",
        "How moist should seed mix be?",
        "Start one labeled seed tray and record the first sprout date.",
        "You can raise strong seedlings from a small packet of seed.",
        ["Why do seedlings need light soon after sprouting?", "What does thinning mean?"],
        "Next: Composting and crop rotation, then season records.",
    ),
    "agriculture-composting": _cur(
        1, ["agriculture-soil-basics"], "Balance greens and browns and keep the pile damp and aired.",
        "Layer green scraps and dry browns in a small compost bin.",
        "What belongs out of home compost?",
        "Build a small compost pile and turn it once a week for a month.",
        "You can turn kitchen and yard waste into useful compost.",
        ["What are greens and what are browns?", "How do you fix a sour, slimy pile?"],
        "Next: Crop rotation and a simple bed map.",
    ),
    "agriculture-crop-rotation": _cur(
        2, ["agriculture-soil-basics"], "Group crops by family and rotate beds each season.",
        "Draw a four-bed map and move each plant family.",
        "Why does repeating one family invite pests and disease?",
        "Make a season bed map with water access and pollinator space.",
        "You can plan a garden that changes beds instead of tiring the soil.",
        ["What is crop rotation?", "Why leave room for pollinators?"],
        "Next: Seed saving and season records at Level 3.",
    ),
    "food-preservation": _cur(
        2, ["food-pantry-planning"], "Use only tested preservation recipes and clean, labeled containers.",
        "Find one tested recipe from a trusted extension or food-safety source.",
        "What do you do with a swollen or leaking jar?",
        "Preserve one small batch with a tested recipe and label every container.",
        "You can plan safe preserved food and spot anything suspicious.",
        ["Why are tested recipes required?", "What goes on every label?"],
        "Next: A two-week food plan and waste audit.",
    ),
    "food-pantry-planning": _cur(
        0, [], "Inventory what you have and rotate the oldest safe food first.",
        "Sort one pantry shelf oldest-first and list three meals.",
        "What is first in, first out?",
        "Make a one-shelf inventory and a meal list from what you own.",
        "You can plan meals from your pantry and cut waste.",
        ["How do you store dry goods?", "What do you set aside from the pantry?"],
        "Next: Safe food handling: clean, separate, cook, chill.",
    ),
    "navigation-map-compass": _cur(
        0, [], "Orient the map, set a bearing and check landmarks.",
        "Measure one bearing and distance on a table map.",
        "How do you check a bearing against the real world?",
        "Plan one local walk on paper with landmarks and a return time.",
        "You can follow a map and compass without a battery.",
        ["What is a bearing?", "Why share your route and return time?"],
        "Next: Pace count and map distance.",
    ),
    "radio-basics": _cur(
        0, [], "Listen first, follow the channel plan and keep emergency traffic clear.",
        "Write the channels or frequencies for your local radio net.",
        "What do you do before transmitting on a busy channel?",
        "Make a local listen plan and practice listening for one evening net.",
        "You can join a radio net politely without blocking emergency traffic.",
        ["Why listen before speaking?", "What makes a check-in useful?"],
        "Next: Weather radio alerts, then licensing and channel plans.",
    ),
    "toolcraft-care": _cur(
        0, [], "Clean, dry, inspect and store tools so they stay safe and sharp.",
        "Clean, dry and oil one hand tool, then store it off the floor.",
        "What should you do first when putting tools away?",
        "Restore one rusty or dull tool and write its care steps.",
        "You can keep a hand tool working for decades with simple care.",
        ["Why does moisture cause rust?", "Where should the cutting edge be stored?"],
        "Next: Choose the right tool, then sharpen and protect edges.",
    ),
    "animal-care-basics": _cur(
        0, [], "Provide clean water, safe shelter, right food and calm handling.",
        "Check water, food, shelter and behavior, then write a vet contact.",
        "Name the daily basics for every animal.",
        "Make an animal care card with food amounts and a vet number.",
        "You can meet an animal's basic needs and notice when something is wrong.",
        ["What do you do for a sick or scared animal?", "When do you call a veterinarian?"],
        "Next: Daily water and feeding routines.",
    ),
    "textiles-mending": _cur(
        0, [], "Match thread and patch and sew small strong stitches.",
        "Mend one small tear with a matched patch and small stitches.",
        "What makes a hand repair strong?",
        "Mend one pocket or bag and test it gently.",
        "You can extend the life of clothes and gear with a needle and thread.",
        ["Why match thread to fabric?", "Why pin before sewing?"],
        "Next: Basic hand stitches and buttons.",
    ),
    "weather-reading": _cur(
        0, [], "Compare the official forecast with the sky and keep a safety margin.",
        "Write the forecast, the sky signs and a turn-back time.",
        "Why set a turn-back time with a safety margin?",
        "Plan one outdoor outing using a forecast, a sky check and a margin.",
        "You can plan around weather instead of being surprised by it.",
        ["What do you check besides the forecast?", "Why move before severe weather arrives?"],
        "Next: Clouds, fronts and pressure.",
    ),
    "repair-decision": _cur(
        0, ["toolcraft-care"], "Diagnose the failed part before choosing repair or replacement.",
        "Find the failed part and compare safety, cost and parts.",
        "What is the first repair step?",
        "Make a repair-or-replace sheet for one household item.",
        "You can decide whether to repair or replace without risking a dangerous failure.",
        ["Why diagnose before buying parts?", "When do you call a qualified person?"],
        "Next: Troubleshoot one fault at a time.",
    ),
    "security-digital-privacy": _cur(
        0, [], "Use strong private keys, updates and backups on every device.",
        "List local-only services, check file permissions and back up one folder.",
        "What makes a safe default for an offline laptop?",
        "Audit one device's private settings and write one fix you finished.",
        "You can protect private data on a local-first device.",
        ["Why does an offline app still need security?", "What do you make before changing a system?"],
        "Next: Authorized testing and account protection.",
    ),
    "security-authorized-testing": _cur(
        1, ["security-digital-privacy"], "Get written permission and agree scope before any test.",
        "Write an authorization sheet with owner, scope, dates and limits.",
        "What turns curiosity into responsible security work?",
        "Write a real authorization and scope sheet for a system you own.",
        "You can test systems safely and legally, and report findings with fixes.",
        ["Why is written permission needed?", "How do you handle a finding?"],
        "Next: Accounts, two-factor and tested backups.",
    ),
    "planning-emergency": _cur(
        0, [], "Write contacts, meeting points, needs and first steps.",
        "Write a household emergency card with contacts and a meeting point.",
        "Which items belong in a household emergency plan?",
        "Make a household emergency card and share copies with everyone at home.",
        "You can turn a stressful hour into a set of small useful steps.",
        ["Why keep the plan on paper?", "Why agree on a physical meeting point?"],
        "Next: Build and rotate an emergency kit.",
    ),
}

# Ladder position, prerequisites and next step for each added topic.
_NEW_LADDER: Dict[str, tuple] = {
    "radio-weather-alerts": (1, ["radio-basics"], "Next: Radio licenses and channel plans, so every transmission is legal."),
    "radio-licensing-channels": (2, ["radio-weather-alerts"], "Next: Net check-in practice with a clear call sign."),
    "radio-net-practice": (3, ["radio-licensing-channels"], "Next: Join a local net and review weather-alert steps before your next check-in."),
    "first-aid-bleeding-wounds": (1, ["first-aid-basics"], "Next: Breathing emergencies, where calling early matters most."),
    "first-aid-breathing-emergency": (2, ["first-aid-bleeding-wounds"], "Next: Build a first aid kit and a training plan."),
    "first-aid-kit-training-plan": (3, ["first-aid-breathing-emergency"], "Next: Take a local first aid course and review your kit every six months."),
    "navigation-pace-distance": (1, ["navigation-map-compass"], "Next: Terrain and offline map backup."),
    "navigation-terrain-offline-maps": (2, ["navigation-pace-distance"], "Next: Plan and walk a safe route drill."),
    "navigation-route-drill": (3, ["navigation-terrain-offline-maps"], "Next: Repeat the route drill on a new local trail and review your bearings."),
    "textiles-basic-stitches": (1, ["textiles-mending"], "Next: Repair packs, tarps and straps."),
    "textiles-gear-repair": (2, ["textiles-basic-stitches"], "Next: Care, storage and reproofing."),
    "textiles-care-and-reproofing": (3, ["textiles-gear-repair"], "Next: Care for one seasonal item and review the care-label steps."),
    "weather-clouds-fronts": (1, ["weather-reading"], "Next: Severe weather safety moves."),
    "weather-severe-safety": (2, ["weather-clouds-fronts"], "Next: Keep a weather observation log."),
    "weather-observation-log": (3, ["weather-severe-safety"], "Next: Review your weather log weekly and compare it with the official forecast."),
    "repair-troubleshooting": (1, ["repair-decision"], "Next: Parts, manuals and safe substitutes."),
    "repair-parts-manuals": (2, ["repair-troubleshooting"], "Next: Keep a preventive maintenance log."),
    "repair-maintenance-log": (3, ["repair-parts-manuals"], "Next: Set a yearly maintenance review and call a qualified person for unsafe repairs."),
    "planning-emergency-kit": (1, ["planning-emergency"], "Next: Contact plan and practice drills."),
    "planning-communication-drills": (2, ["planning-emergency-kit"], "Next: Two-week continuity and review."),
    "planning-continuity-review": (3, ["planning-communication-drills"], "Next: Review the plan with your household every year and update the kit."),
    "shelter-heating-carbon-monoxide": (1, ["survival-shelter"], "Next: Shelter in place or evacuate."),
    "shelter-indoor-emergency": (2, ["shelter-heating-carbon-monoxide"], "Next: Low-cost weatherproofing, to stop drafts and keep heat in."),
    "shelter-weatherproofing": (3, ["shelter-indoor-emergency"], "Next: Recheck weatherproofing each season and fix only safe, low-level items."),
    "fire-cooking-safety": (1, ["fire-safety"], "Next: Smoke alarms and extinguisher limits."),
    "fire-smoke-alarms-extinguishers": (2, ["fire-cooking-safety"], "Next: Wildfire readiness around the home."),
    "fire-wildfire-preparedness": (3, ["fire-smoke-alarms-extinguishers"], "Next: Review your escape route and smoke alarms every year with the household."),
    "water-boiling-disinfection": (1, ["water-purification"], "Next: Filter and store water safely."),
    "water-filtration-storage": (2, ["water-boiling-disinfection"], "Next: Water sources and a household plan."),
    "water-source-emergency-plan": (3, ["water-filtration-storage"], "Next: Review your water plan every year and follow local health department notices."),
    "toolcraft-choosing-tools": (1, ["toolcraft-care"], "Next: Sharpen and protect edges."),
    "toolcraft-sharpening-edges": (2, ["toolcraft-choosing-tools"], "Next: Set up a dry, labeled tool wall."),
    "toolcraft-workshop-storage": (3, ["toolcraft-sharpening-edges"], "Next: Organize one new tool zone and recheck edge protection each month."),
    "animal-care-water-feed": (1, ["animal-care-basics"], "Next: Spot illness and biosecurity."),
    "animal-care-health-observation": (2, ["animal-care-water-feed"], "Next: Animal emergency and disaster plan."),
    "animal-care-disaster-plan": (3, ["animal-care-health-observation"], "Next: Recheck supplies yearly and confirm your veterinarian's emergency contact."),
    "scavenging-tool-and-fastener-rescue": (2, ["scavenging-material-sorting"], "Next: Build with safe salvaged materials."),
    "scavenging-upcycling-project": (3, ["scavenging-tool-and-fastener-rescue"], "Next: Test your built item gently and record which salvage materials proved trustworthy."),
    "electrical-low-voltage-circuits": (2, ["electrical-multimeter"], "Next: Trace a dead low-voltage circuit."),
    "electrical-troubleshooting-low-voltage": (3, ["electrical-low-voltage-circuits"], "Next: Build one safe low-voltage test circuit and review your stop rules."),
    "energy-charge-controller-fusing": (2, ["energy-solar-basics"], "Next: An honest home power audit."),
    "energy-power-audit": (3, ["energy-charge-controller-fusing"], "Next: Measure one real load for a week and compare it with your audit."),
    "food-safe-handling": (1, ["food-pantry-planning"], "Next: Safe food preservation with tested recipes."),
    "food-storage-waste-audit": (3, ["food-preservation"], "Next: Repeat the waste audit next month and update your two-week list."),
    "security-accounts-backups": (2, ["security-digital-privacy"], "Next: Lost-device and incident plan."),
    "security-incident-response": (3, ["security-accounts-backups", "security-authorized-testing"], "Next: Test one restore from backup and review your incident card."),
    "survival-exposure-protection": (2, ["survival-priorities"], "Next: Run a daylight group drill."),
    "survival-group-drill": (3, ["survival-signaling", "survival-exposure-protection"], "Next: Repeat the drill in a new local place and review what slowed the group down."),
    "mechanical-troubleshooting": (3, ["mechanical-bicycle", "mechanical-fasteners"], "Next: Keep a maintenance log and stop for brakes, cracked frames or pressure systems."),
    "coding-local-automation": (3, ["coding-functions-tests", "coding-version-control"], "Next: Add one test and one backup step before sharing the tool."),
    "agriculture-seed-saving-records": (3, ["agriculture-crop-rotation", "agriculture-seed-starting"], "Next: Compare this season's records with next season's plan before ordering seed."),
}

# Survival flagship ladder positions, prerequisites and next steps.
_NEW_LADDER.update(_batch_s.LADDER)

# Scavenging, recycling and safe reuse ladder positions, prerequisites and next steps.
_NEW_LADDER.update(_batch_r.LADDER)


def _collect(attr: str, empty: type) -> Any:
    if empty is dict:
        out: Dict[str, Any] = {}
        for batch in _BATCHES:
            for key, value in getattr(batch, attr, {}).items():
                out[key] = value
        return out
    out_list: List[Any] = []
    for batch in _BATCHES:
        out_list.extend(getattr(batch, attr, []))
    return out_list


EXTRA_TOPICS: List[Dict[str, Any]] = _collect("EXTRA_TOPICS", list)
EXTRA_LESSONS: Dict[str, Dict[str, Any]] = _collect("EXTRA_LESSONS", dict)
EXTRA_FIELD_TASKS: Dict[str, Dict[str, Any]] = _collect("EXTRA_FIELD_TASKS", dict)
EXTRA_GLOSSARY: List[Dict[str, str]] = _collect("EXTRA_GLOSSARY", list)
EXTRA_TOPIC_GLOSSARY: Dict[str, List[str]] = _collect("EXTRA_TOPIC_GLOSSARY", dict)

CURRICULUM: Dict[str, Dict[str, Any]] = {key: dict(value) for key, value in _EXISTING_CURRICULUM.items()}
for _batch in _BATCHES:
    for _tid, _entry in _batch.EXTRA_CURRICULUM.items():
        if _tid not in _NEW_LADDER:
            raise ValueError(f"missing ladder position for {_tid}")
        _stage, _prereqs, _next_step = _NEW_LADDER[_tid]
        _full = {
            "stage": int(_stage),
            "prerequisites": list(_prereqs),
            "level_goal": str(_entry["level_goal"]),
            "practice": str(_entry["practice"]),
            "check": str(_entry["check"]),
            "project": str(_entry["project"]),
            "payoff": str(_entry["payoff"]),
            "review_prompts": [str(item) for item in _entry["review_prompts"]],
            "next_step": _next_step,
            "source_ids": list(_entry.get("source_ids") or []),
        }
        CURRICULUM[_tid] = _full

# Attach each new topic id to the source cards named in its curriculum entry.
SOURCE_TOPIC_ADDITIONS: Dict[str, List[str]] = {}
for _topic_id, _entry in CURRICULUM.items():
    for _card_id in _entry.get("source_ids") or []:
        SOURCE_TOPIC_ADDITIONS.setdefault(str(_card_id), []).append(_topic_id)

# Extra card-to-topic links from the Survival and Recycling modules
# (for existing topics that gain new verified source cards).
for _extension in (_batch_s, _batch_r):
    for _card_id, _topic_ids in _extension.SOURCE_TOPIC_ADDITIONS.items():
        bucket = SOURCE_TOPIC_ADDITIONS.setdefault(str(_card_id), [])
        for _topic_id in _topic_ids:
            if _topic_id not in bucket:
                bucket.append(_topic_id)


def stage_name(level: int) -> str:
    """Return the display name for one ladder level (0-3)."""
    level = max(0, min(len(LADDER_STAGES) - 1, int(level)))
    return str(LADDER_STAGES[level]["name"])


def apply_to_topics(
    topics: Sequence[Dict[str, Any]],
    sources_module: Any,
    objectives: Optional[Dict[str, Sequence[str]]] = None,
) -> None:
    """Attach ladder, curriculum and provenance fields to every finished topic."""
    import copy

    objectives = objectives or {}

    for topic in topics:
        cur = CURRICULUM.get(str(topic.get("id") or ""))
        if not cur:
            continue
        topic["prerequisites"] = list(cur["prerequisites"])
        topic["ladder_level"] = int(cur["stage"])
        topic["stage"] = stage_name(topic["ladder_level"])
        topic["curriculum"] = copy.deepcopy(
            {
                "stage": topic["ladder_level"],
                "stage_name": topic["stage"],
                "prerequisites": list(cur["prerequisites"]),
                "level_goal": cur["level_goal"],
                "objectives": [str(item) for item in (objectives.get(topic["id"]) or [])],
                "practice": cur["practice"],
                "check": cur["check"],
                "project": cur["project"],
                "payoff": cur["payoff"],
                "review_prompts": list(cur["review_prompts"]),
                "next_step": cur["next_step"],
            }
        )
        topic["safety_critical"] = str(topic.get("domain") or "") in SAFETY_CRITICAL_DOMAINS
        cards = sources_module.sources_for_topic(topic["id"])
        topic["provenance"] = {
            "standard": PROVENANCE_STANDARD,
            "source_ids": [str(card.get("id")) for card in cards if card.get("id")],
            "checked_at": str(sources_module.CHECKED_AT),
            "review_at": str(sources_module.REVIEW_AT),
        }
        if topic["safety_critical"]:
            safety = list(topic.get("safety") or [])
            if STOP_AND_GET_HELP not in safety:
                safety.append(STOP_AND_GET_HELP)
            topic["safety"] = safety


def ladder_for_topics(topics: Sequence[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """Group topics into a four-stage ladder for every domain."""
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for topic in topics:
        domain = str(topic.get("domain") or "custom")
        level = int(topic.get("ladder_level") or 0)
        rows = grouped.setdefault(domain, [{"level": s["level"], "name": s["name"], "topics": []} for s in LADDER_STAGES])
        rows[max(0, min(len(rows) - 1, level))]["topics"].append(topic.get("id"))
    return grouped
