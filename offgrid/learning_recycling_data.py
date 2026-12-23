"""Scavenging, recycling and safe-reuse content: topics, curriculum and hazards.

This module extends the Scavenging and Repair ladders and applies a four-part
safety-explanation standard to every lesson in scavenging, recycling, repair,
mechanical, electrical, shelter and survival:

* ``hazard``: what can hurt you and why, in plain words.
* ``recognize``: the signs that tell you the hazard is present.
* ``safe_path``: how to do the task safely at this level, if a safe way exists.
* ``stop_line``: the clear limit where a beginner must stop and get a
  qualified professional or proper disposal.

Each hazard has a verified source card.  No thresholds are invented; where
sources differ, the safer option is taught and the difference is named.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence


def _topic(
    topic_id: str,
    domain: str,
    title: str,
    summary: str,
    why: str,
    risk: str,
    essential: int,
    keywords: Sequence[str],
    safety: Sequence[str] = (),
    prerequisites: Sequence[str] = (),
    estimated_minutes: int = 10,
) -> Dict[str, Any]:
    return {
        "id": topic_id,
        "domain": domain,
        "title": title,
        "summary": summary,
        "why": why,
        "risk": risk,
        "essential": int(max(1, min(5, essential))),
        "keywords": list(keywords),
        "safety": list(safety),
        "prerequisites": list(prerequisites),
        "estimated_minutes": int(max(5, min(45, estimated_minutes))),
        "custom": False,
    }


_STOP = (
    "Stop and get help from a qualified professional or local emergency service if anything is outside this lesson's safe beginner scope.",
)

RECYCLING_TOPICS: List[Dict[str, Any]] = [
    _topic(
        "scavenging-identify-materials",
        "scavenging",
        "Identify useful materials safely",
        "Tell common safe materials apart (metal, wood, glass, plastic, fabric) and spot items to leave alone.",
        "Knowing what an item is made of tells you if it can be cleaned, tested, reused or must be left alone.",
        "medium",
        4,
        ["material", "metal", "wood", "glass", "plastic", "fabric"],
        safety=list(_STOP) + [
            "Leave unknown containers, batteries, tanks and dusty material untouched; do not open, smell, puncture or carry them away.",
            "Wear gloves for dirty items and wash hands after sorting.",
        ],
        estimated_minutes=10,
    ),
    _topic(
        "recycling-reduce-reuse-recycle",
        "scavenging",
        "Recycle right: reduce, reuse, recycle",
        "Use the waste hierarchy: reduce and reuse first, recycle only what local programs accept, and throw out when in doubt.",
        "Wishful recycling can send a whole load to the trash and can jam sorting machines.",
        "low",
        4,
        ["waste hierarchy", "recycling", "contamination", "tangler", "local rules"],
        safety=list(_STOP) + [
            "Check local recycling rules before placing anything in a bin.",
            "Take batteries, fuel, chemicals and pressurized containers to household hazardous waste or a battery recycler; never put them in a recycling bin.",
        ],
        estimated_minutes=8,
    ),
    _topic(
        "scavenging-clean-decontaminate",
        "scavenging",
        "Clean and decontaminate before reuse",
        "Wash hard, non-porous items with soap and water, dry them fully, and throw away porous items that cannot be cleaned.",
        "Dirt, germs and mold stay on salvaged items and spread to hands, food and homes if they are not cleaned.",
        "medium",
        4,
        ["soap", "water", "porous", "mold", "gloves", "goggles", "ventilation"],
        safety=list(_STOP) + [
            "Use one cleaner at a time in fresh air and never mix cleaning products; bleach with ammonia or any other cleaner can make toxic gas.",
            "Wear gloves, eye protection and an N95 respirator when mold or heavy dust may be present.",
        ],
        prerequisites=["scavenging-identify-materials"],
        estimated_minutes=12,
    ),
    _topic(
        "scavenging-test-before-reuse",
        "scavenging",
        "Test before you reuse",
        "Check cords, plugs, locks, frames and, where safe, low-voltage batteries or lamps before an item goes back into use.",
        "A quick safe check catches damage before a reused item shocks, cuts or burns someone.",
        "high",
        5,
        ["inspect", "cord", "plug", "damage", "test", "low-voltage"],
        safety=list(_STOP) + [
            "Unplug before inspecting and replace damaged cords with the correct part; do not open mains-powered cases or repair damaged cords with tape.",
            "Test only low-voltage items with a meter you have checked on a known source.",
        ],
        prerequisites=["scavenging-material-sorting"],
        estimated_minutes=12,
    ),
    _topic(
        "scavenging-sort-and-store",
        "scavenging",
        "Sort and store salvage safely",
        "Keep dry, labeled bins for material types, store batteries and chemicals apart, and keep all salvage out of reach of children and pets.",
        "Good storage stops rust, mold, leaks, fires and cuts, and makes the next project faster.",
        "medium",
        4,
        ["label", "dry storage", "battery", "chemical", "containment", "secondary containment"],
        safety=list(_STOP) + [
            "Keep fuel, chemicals, batteries and pressurized containers out of general salvage bins and food areas.",
            "Keep dry, labeled, covered bins off the floor and away from children and pets.",
        ],
        prerequisites=["scavenging-material-sorting"],
        estimated_minutes=12,
    ),
    _topic(
        "scavenging-hazard-walkaway",
        "scavenging",
        "Walk-away hazards in salvage",
        "Recognize batteries, capacitors, refrigerants, lead paint, asbestos, fuel containers, pressurized tanks, mold and e-waste before you touch them.",
        "Some salvage can hurt you long before it looks dangerous. Naming the hazard tells you when to walk away.",
        "high",
        5,
        ["hazard", "walk away", "battery", "asbestos", "mold", "refrigerant", "propane"],
        safety=list(_STOP) + [
            "Leave unknown containers, batteries, tanks and appliance parts untouched; never open, puncture, burn, smell or carry them away.",
            "If an item is damaged, leaking, swollen, dusty or unlabeled, do not touch it; keep others away and call local authorities or a professional.",
        ],
        prerequisites=["scavenging-safe-salvage"],
        estimated_minutes=15,
    ),
    _topic(
        "repair-cords-and-casings",
        "repair",
        "Cords, plugs and casings",
        "Unplug, inspect and decide whether a damaged cord or casing can be replaced safely, or the item must leave service.",
        "Damaged cords and cracked casings expose live wires and can cause shocks or fires.",
        "high",
        5,
        ["cord", "plug", "strain relief", "cracked", "replace", "unplug"],
        safety=list(_STOP) + [
            "Unplug before inspecting. Never tape, splice or alter a damaged cord or plug blades.",
            "Replace damaged cords with the correct manufacturer part; leave fixed wiring and mains repairs to a qualified electrician.",
        ],
        prerequisites=["repair-decision", "electrical-safety"],
        estimated_minutes=10,
    ),
    _topic(
        "scavenging-hazard-batteries",
        "scavenging",
        "Batteries and damaged battery packs",
        "Handle everyday and damaged lithium-ion batteries safely: tape terminals, use non-flammable storage, recycle at a collection point and never trash them.",
        "Lithium-ion batteries can catch fire when crushed, shorted or damaged, and batteries in trash trucks and recycling plants start real fires.",
        "high",
        5,
        ["lithium-ion", "battery", "swollen", "tape terminals", "household hazardous waste", "non-flammable"],
        safety=list(_STOP) + [
            "Never put batteries in household trash or recycling bins. Tape terminals or bag each battery separately.",
            "If a battery is swollen, cracked, leaking, hot or hissing, do not charge, puncture or carry it loose; keep it away from flammables, use non-flammable storage and call local household hazardous waste or emergency services for a fire risk.",
        ],
        prerequisites=["scavenging-hazard-walkaway"],
        estimated_minutes=14,
    ),
    _topic(
        "scavenging-hazard-capacitors-refrigerants",
        "scavenging",
        "Capacitors and refrigerants",
        "Treat capacitors as energized even after unplugging, and keep refrigerant circuits sealed and intact for qualified recovery.",
        "Capacitors can hold a dangerous charge after power is off, and venting refrigerant is illegal in many places and harmful to the environment.",
        "high",
        5,
        ["capacitor", "stored energy", "refrigerant", "venting", "appliance", "qualified technician"],
        safety=list(_STOP) + [
            "Keep microwaves, power supplies, air conditioners, fridges and other sealed units closed and use a qualified technician or retailer take-back; do not open them because they may hold capacitors or refrigerant.",
            "Do not cut, bend or puncture refrigerant lines. Use retailer take-back, municipal bulky pickup or a qualified technician.",
        ],
        prerequisites=["scavenging-hazard-walkaway", "electrical-safety"],
        estimated_minutes=14,
    ),
    _topic(
        "scavenging-hazard-building-materials",
        "scavenging",
        "Lead paint and asbestos in old materials",
        "Spot old painted wood, peeling paint, textured ceilings, insulation and pipe wrap that may contain lead or asbestos, and leave them intact.",
        "Lead dust and asbestos fibers can cause lasting harm when sanded, swept, sawed or broken, and you cannot tell by looking.",
        "high",
        5,
        ["lead paint", "1978", "asbestos", "dust", "HEPA", "certified renovator"],
        safety=list(_STOP) + [
            "Homes built before 1978 may have lead paint. Assume lead until a certified inspector tests it; never dry sand, scrape or sweep old paint.",
            "Treat crumbling insulation, pipe wrap, ceiling texture and old shingles as possible asbestos, leave it in place and call a trained professional; do not touch, break, cut, sweep or vacuum it with a normal vacuum.",
        ],
        prerequisites=["scavenging-hazard-walkaway"],
        estimated_minutes=15,
    ),
    _topic(
        "scavenging-hazard-chemicals-tanks-mold",
        "scavenging",
        "Chemical containers, tanks and mold",
        "Recognize fuel and chemical containers, pressurized tanks and mold, and use the safe disposal or cleaning path for each.",
        "Leftover fuel, unknown chemicals, damaged cylinders and moldy porous items are common salvage finds that need a specific safe route.",
        "high",
        5,
        ["household hazardous waste", "propane", "pressurized cylinder", "mold", "label", "ventilation"],
        safety=list(_STOP) + [
            "Never open, smell, empty, burn or reuse an unknown or fuel container for food or water. Take it to household hazardous waste.",
            "Take damaged, rusty or fire-damaged cylinders to a qualified supplier or household hazardous waste; never refill a single-use cylinder or puncture or trash it. Clean only small mold areas with PPE and fresh air.",
        ],
        prerequisites=["scavenging-hazard-walkaway"],
        estimated_minutes=15,
    ),
    _topic(
        "scavenging-hazard-e-waste",
        "scavenging",
        "E-waste: screens, devices and parts",
        "Decide when electronics can be donated or repaired and when they must go to a certified recycler or household hazardous waste site.",
        "Old screens and devices hold lead, batteries and other hazards, and hidden personal data needs to be removed before disposal.",
        "high",
        5,
        ["e-waste", "CRT", "lead", "certified recycler", "data", "donation"],
        safety=list(_STOP) + [
            "Take screens, CRTs, sealed battery cases and other e-waste to a certified electronics recycler; do not break, crush, open or burn them.",
            "Remove batteries where the maker says they come out, delete personal data and use a certified electronics recycler.",
        ],
        prerequisites=["scavenging-hazard-walkaway"],
        estimated_minutes=14,
    ),
    _topic(
        "scavenging-reuse-pathways",
        "scavenging",
        "Reuse, repair, recycle or walk away",
        "Match each salvaged item to the safest path: reuse for its original job, repair, upcycle, recycle, household hazardous waste or trash.",
        "The safest reuse keeps an item doing the same job. A clever idea can be unsafe if the material is wrong for food, heat, load or weather.",
        "medium",
        4,
        ["reuse", "repair", "upcycle", "recycle", "walk away", "original use"],
        safety=list(_STOP) + [
            "Use only clean, food-grade containers for food and water; never store food or water in containers that held chemicals, fuel or unknown liquids.",
            "Reuse heat-resistant, electrical and load-bearing items only for their maker's intended job; recycle or dispose of them when they cannot be used safely.",
        ],
        prerequisites=["scavenging-material-sorting", "scavenging-test-before-reuse"],
        estimated_minutes=12,
    ),
    _topic(
        "recycling-disposal-right-answer",
        "scavenging",
        "When recycling or disposal is the right answer",
        "Use local rules, the waste hierarchy and hazard limits to choose recycling, household hazardous waste or the trash bin.",
        "Not everything should be reused, and not everything belongs in a recycling bin. The right bin protects workers and keeps recycling working.",
        "medium",
        4,
        ["wishcycling", "tangler", "household hazardous waste", "local rules", "disposal"],
        safety=list(_STOP) + [
            "Keep recyclables clean and dry, and keep food, liquids, plastic bags and cords out of the recycling bin.",
            "Batteries, fuel, chemicals, pressurized tanks, paint and e-waste go to a household hazardous waste site or certified recycler, not the trash or recycling.",
        ],
        prerequisites=["recycling-reduce-reuse-recycle", "scavenging-clean-decontaminate"],
        estimated_minutes=12,
    ),
    _topic(
        "scavenging-upcycle-plan",
        "scavenging",
        "Plan a safe upcycling project",
        "Plan one small upcycle with a tested material, a safe load or use, protective equipment and a recycle-or-dispose fallback.",
        "A written plan shows which salvaged parts are safe to use and which should be recycled or left alone before you build.",
        "medium",
        4,
        ["upcycle", "plan", "material", "test", "load", "fallback"],
        safety=list(_STOP) + [
            "Test the finished item gently and slowly. Do not use salvaged items for food, fire, overhead loads, pressure or mains electricity.",
            "Keep a fallback: if a part is cracked, contaminated or unknown, recycle or dispose of it instead.",
        ],
        prerequisites=["scavenging-upcycling-project", "scavenging-reuse-pathways"],
        estimated_minutes=15,
    ),
    _topic(
        "scavenging-recycling-capstone",
        "scavenging",
        "Recycling and salvage capstone",
        "Run a safe sort drill with real and pretend hazards, choose reuse, recycle or walk away for each item, and teach one rule back.",
        "A calm sort drill shows you can apply the hazard rules to a mixed pile without taking risks.",
        "medium",
        4,
        ["capstone", "sort", "hazard", "decision", "teach back"],
        safety=list(_STOP) + [
            "Practice only with clean, safe household items and picture cards for hazards. Never bring real damaged batteries, chemicals or asbestos into a drill.",
            "Stop at once for any sharp edge, leak, smell, heat or doubt, and move to a safe distance.",
        ],
        prerequisites=[
            "scavenging-upcycle-plan",
            "scavenging-hazard-e-waste",
            "recycling-disposal-right-answer",
        ],
        estimated_minutes=18,
    ),
]

LADDER: Dict[str, tuple] = {
    "scavenging-identify-materials": (0, [], "Next: Sort safe materials and build a recycling-right habit."),
    "recycling-reduce-reuse-recycle": (0, [], "Next: Clean and decontaminate safe items before reuse."),
    "scavenging-clean-decontaminate": (1, ["scavenging-identify-materials"], "Next: Test safe items before reuse."),
    "scavenging-test-before-reuse": (1, ["scavenging-material-sorting"], "Next: Store safe items so they stay safe."),
    "scavenging-sort-and-store": (1, ["scavenging-material-sorting"], "Next: Learn the walk-away hazards."),
    "scavenging-hazard-walkaway": (1, ["scavenging-safe-salvage"], "Next: Battery and e-waste hazards."),
    "repair-cords-and-casings": (1, ["repair-decision", "electrical-safety"], "Next: Choose reuse, repair, recycle or disposal."),
    "scavenging-hazard-batteries": (2, ["scavenging-hazard-walkaway"], "Next: Capacitors and refrigerants."),
    "scavenging-hazard-capacitors-refrigerants": (2, ["scavenging-hazard-walkaway", "electrical-safety"], "Next: Building material hazards."),
    "scavenging-hazard-building-materials": (2, ["scavenging-hazard-walkaway"], "Next: Chemical containers, tanks and mold."),
    "scavenging-hazard-chemicals-tanks-mold": (2, ["scavenging-hazard-walkaway"], "Next: E-waste and CRT recycling."),
    "scavenging-hazard-e-waste": (2, ["scavenging-hazard-walkaway"], "Next: Reuse, recycle or walk away paths."),
    "scavenging-reuse-pathways": (2, ["scavenging-material-sorting", "scavenging-test-before-reuse"], "Next: Decide when recycling or disposal is right."),
    "recycling-disposal-right-answer": (2, ["recycling-reduce-reuse-recycle", "scavenging-clean-decontaminate"], "Next: Plan a safe upcycle."),
    "scavenging-upcycle-plan": (3, ["scavenging-upcycling-project", "scavenging-reuse-pathways"], "Next: Run the recycling and salvage capstone."),
    "scavenging-recycling-capstone": (3, ["scavenging-upcycle-plan", "scavenging-hazard-e-waste", "recycling-disposal-right-answer"], "Next: Repeat the sort drill monthly and update local rules."),
}


def _cur(
    goal: str,
    practice: str,
    check: str,
    project: str,
    payoff: str,
    reviews: Sequence[str],
    source_ids: Sequence[str],
) -> Dict[str, Any]:
    return {
        "level_goal": goal,
        "practice": practice,
        "check": check,
        "project": project,
        "payoff": payoff,
        "review_prompts": list(reviews),
        "source_ids": list(source_ids),
    }


RECYCLING_CURRICULUM: Dict[str, Dict[str, Any]] = {
    "scavenging-identify-materials": _cur(
        "Tell common safe materials apart and spot items to leave alone.",
        "Sort five clean household items by material and write one hazard you would check first.",
        "Name three materials that are safe to clean and reuse, and three items to walk away from.",
        "Make a one-page material guide with drawings and a walk-away list.",
        "You can look at a discarded item and name its material and first safety check.",
        ["Which materials are easy to clean and reuse?", "What should you never open or carry away?"],
        ["epa-waste-hierarchy", "epa-recycling-faq", "epa-recycling-right"],
    ),
    "recycling-reduce-reuse-recycle": _cur(
        "Use the waste hierarchy and recycle right in your area.",
        "Check your local recycling program's accepted list and label a sample bin.",
        "Name the waste hierarchy order and two things that must stay out of a recycling bin.",
        "Make a recycling-right card for your kitchen and fix one wrong item in your bin.",
        "You can choose reduce, reuse, recycle or trash with local rules in mind.",
        ["Why can one wrong item spoil a recycling load?", "What does 'when in doubt, throw it out' mean?"],
        ["epa-waste-hierarchy", "epa-recycling-right", "epa-recycling-faq"],
    ),
    "scavenging-clean-decontaminate": _cur(
        "Clean hard items with soap and water, dry them fully and discard porous moldy items.",
        "Wash and dry one safe hard item, and mark one porous item for discard.",
        "Say the steps for cleaning a moldy hard surface and the rule about mixing cleaners.",
        "Set up a small cleaning station with gloves, soap, cloths, fresh air and a discard bag.",
        "You can clean a safe salvaged item without spreading dirt or mold.",
        ["Why must porous items be discarded when moldy?", "What never goes with bleach?"],
        ["epa-mold-cleanup", "cdc-mold-cleanup", "cdc-bleach-safety"],
    ),
    "scavenging-test-before-reuse": _cur(
        "Inspect before reuse and replace anything with a damaged cord, plug, casing or lock.",
        "Inspect three clean items with a checklist and mark each safe, repair or retire.",
        "Name four damage signs that take an item out of use.",
        "Make an inspection checklist and use it on one shelf of stored items.",
        "You can catch damage before a reused item hurts someone.",
        ["Why replace, not tape, a damaged cord?", "What is safe to test with a meter?"],
        ["cpsc-extension-cords", "usfa-prevention", "epa-electronics-recycling"],
    ),
    "scavenging-sort-and-store": _cur(
        "Store salvage in dry, labeled bins with hazards kept apart.",
        "Label three bins and set up one dry shelf off the floor.",
        "Name three things that must never share a general salvage bin.",
        "Organize one small salvage corner with labels, containment and a hazard box.",
        "You can find the part you need quickly and keep your storage safe.",
        ["Why keep batteries and chemicals out of general bins?", "Why label and dry storage?"],
        ["epa-household-hazardous-waste", "epa-damaged-batteries", "epa-recycling-right"],
    ),
    "scavenging-hazard-walkaway": _cur(
        "Name the nine common salvage hazards and the walk-away signs for each.",
        "Match hazard picture cards to the right action: handle safely or walk away.",
        "List five hazards that need a professional or proper disposal route.",
        "Make a walk-away poster for your workshop or garage with local collection numbers.",
        "You can spot a hazardous find and stop before it hurts you.",
        ["What are the walk-away signs on a battery or tank?", "Why can't you tell asbestos or lead paint by looking?"],
        ["epa-household-hazardous-waste", "epa-damaged-batteries", "cpsc-extension-cords", "epa-mold-cleanup"],
    ),
    "repair-cords-and-casings": _cur(
        "Unplug, inspect and replace damaged cords or retire the item.",
        "Inspect three cords and plugs against a checklist and tag any damaged one out of use.",
        "Name the damage signs that mean replace, and the two things you never do to a damaged cord.",
        "Do a cord and casing safety sweep of one room and replace or retire one bad item.",
        "You can decide when a cord or casing is safe and when the item must leave service.",
        ["Why is tape on a cord a bad repair?", "What does a hot plug tell you?"],
        ["cpsc-extension-cords", "usfa-prevention", "epa-electronics-recycling"],
    ),
    "scavenging-hazard-batteries": _cur(
        "Keep batteries out of trash, tape terminals, store damaged ones safely and use a collection point.",
        "Tape the terminals of one spent battery or find the nearest battery drop-off.",
        "State the signs of a damaged lithium-ion battery and the four storage steps for one.",
        "Make a battery safety box with non-flammable material and a local drop-off list.",
        "You can handle and route batteries without starting a fire.",
        ["Why do lithium batteries cause fires in trash trucks?", "How do you store a damaged battery until disposal?"],
        ["epa-damaged-batteries", "epa-li-ion-batteries", "epa-electronics-recycling", "epa-crts"],
    ),
    "scavenging-hazard-capacitors-refrigerants": _cur(
        "Treat capacitors as energized and keep refrigerant circuits sealed for qualified recovery.",
        "Find the warning labels on a microwave, fridge or AC unit without opening any panel.",
        "Name two appliances that may hold a dangerous capacitor or refrigerant and the safe disposal path.",
        "Write a take-back and disposal card for large appliances and electronics in your area.",
        "You can recognize stored-energy and refrigerant hazards and choose the right professional route.",
        ["Why can a capacitor shock you after unplugging?", "Why is venting refrigerant illegal and unsafe?"],
        ["osha-stored-energy", "osha-lockout-tagout", "epa-section608-venting", "epa-appliance-disposal"],
    ),
    "scavenging-hazard-building-materials": _cur(
        "Recognize likely lead paint and asbestos and leave it intact for certified help.",
        "Check the age of your home and list surfaces that could hide lead paint or asbestos.",
        "State the lead-paint year cutoff, three possible asbestos materials and the no-disturb rules.",
        "Make an old-materials checklist and find one local certified inspector or renovator.",
        "You can spot old-material hazards and avoid making dust or fibers.",
        ["Why is dry sanding a pre-1978 surface risky?", "What do you do with crumbling pipe wrap?"],
        ["epa-lead-safe-diy", "epa-asbestos-home", "epa-mold-cleanup"],
    ),
    "scavenging-hazard-chemicals-tanks-mold": _cur(
        "Route fuel, unknown chemicals, pressurized cylinders and moldy items to the right safe path.",
        "Check labels on three household products and find your local household hazardous waste site.",
        "Name the label words that mark household hazardous waste and the three cylinder rules.",
        "Build a household hazardous waste box and a mold cleanup kit with PPE.",
        "You can recognize and route chemical, tank and mold hazards without touching them.",
        ["What do you never do with an unknown container?", "When can you clean mold yourself and when do you get help?"],
        ["epa-household-hazardous-waste", "perc-propane-cylinders", "ecfr-173-301", "epa-mold-cleanup"],
    ),
    "scavenging-hazard-e-waste": _cur(
        "Donate, repair or send e-waste to a certified recycler after removing batteries and personal data.",
        "Pick one old device and write its route: donate, repair, certified recycle or household hazardous waste.",
        "Name what a CRT contains, why data needs removing and what makes a recycler certified.",
        "Clear personal data from one old device and route it to a certified collection point.",
        "You can keep e-waste out of the trash and handle old screens safely.",
        ["Why should CRTs not be broken?", "What do you do before donating a phone or laptop?"],
        ["epa-electronics-recycling", "epa-crts", "epa-li-ion-batteries"],
    ),
    "scavenging-reuse-pathways": _cur(
        "Match each item to reuse, repair, upcycle, recycle or walk away.",
        "Write one reuse, one repair and one walk-away decision for three found items.",
        "Explain why a chemical container is never safe for food or water.",
        "Run a five-item reuse-or-walk-away sort with reasons written for each.",
        "You can choose the safest path for a found item instead of guessing.",
        ["When is reuse the safest choice?", "When does upcycling become a bad idea?"],
        ["epa-waste-hierarchy", "epa-recycling-right", "epa-recycling-faq"],
    ),
    "recycling-disposal-right-answer": _cur(
        "Choose recycling, household hazardous waste or trash using local rules and hazards.",
        "Make a four-column card: recycle, household hazardous waste, trash, repair or donate.",
        "Name three items that belong in household hazardous waste and two tanglers that jam recycling.",
        "Audit one week of household waste and fix two wrong-bin choices.",
        "You can put the right thing in the right place and explain why.",
        ["What is wishcycling?", "Why do plastic bags and cords go in the trash, not recycling?"],
        ["epa-recycling-faq", "epa-recycling-right", "epa-household-hazardous-waste"],
    ),
    "scavenging-upcycle-plan": _cur(
        "Write and test a small upcycle plan with a safe material and a fallback route.",
        "Write a one-page plan with material, use, PPE, test and fallback.",
        "Name the four uses you should not give salvaged material.",
        "Build and gently test one small upcycled item, then record the result.",
        "You can turn salvage into something useful while keeping a safety margin.",
        ["Why test a finished item gently?", "Which uses are off limits for salvaged material?"],
        ["epa-waste-hierarchy", "epa-recycling-faq", "epa-electronics-recycling"],
    ),
    "scavenging-recycling-capstone": _cur(
        "Sort a mixed set safely and explain each reuse, recycle or walk-away choice.",
        "Run a 15-minute picture-card and clean-item sort drill with a partner.",
        "Justify six decisions and name the stop line for the hazard cards.",
        "Host a household sort drill, debrief one gap and update your local rules card.",
        "You can lead a safe salvage sort and teach the hazard rules back.",
        ["Which item in the drill was easiest to mis-sort?", "What is your stop line for a leaking or swollen item?"],
        ["epa-recycling-faq", "epa-household-hazardous-waste", "epa-electronics-recycling", "epa-waste-hierarchy"],
    ),
}

def _mc(prompt: str, options: Sequence[str], answer: str, explanation: str, hint: str, xp: int = 12) -> Dict[str, Any]:
    return {"type": "multiple_choice", "prompt": prompt, "options": list(options), "answer": answer, "explanation": explanation, "hint": hint, "xp": xp}


def _sc(prompt: str, correct: str, wrong1: str, wrong2: str, explanation: str, hint: str, xp: int = 12) -> Dict[str, Any]:
    return {"type": "scenario_choice", "prompt": prompt, "options": [correct, wrong1, wrong2], "answer": correct, "explanation": explanation, "hint": hint, "xp": xp}


def _tf(prompt: str, truth: bool, explanation: str, hint: str, xp: int = 10) -> Dict[str, Any]:
    return {"type": "true_false", "prompt": prompt, "options": ["true", "false"], "answer": "true" if truth else "false", "explanation": explanation, "hint": hint, "xp": xp}


def _ord(prompt: str, correct: Sequence[str], explanation: str, hint: str, xp: int = 14) -> Dict[str, Any]:
    items = list(correct)
    options = list(reversed(items))
    if options == items:
        options = items[1:] + items[:1]
    return {"type": "order", "prompt": prompt, "options": options, "answer": items, "explanation": explanation, "hint": hint, "xp": xp}


def _final(prompt: str, correct: str, wrong1: str, wrong2: str, explanation: str) -> Dict[str, Any]:
    return {"type": "scenario_choice", "prompt": prompt, "options": [correct, wrong1, wrong2], "answer": correct, "explanation": explanation, "hint": "Choose the plan that lowers risk and checks the result."}


RECYCLING_LESSONS: Dict[str, Dict[str, Any]] = {
    "scavenging-identify-materials": {
        "story": "A curb pile holds a wooden stool, a glass jar, a metal bracket, a plastic crate, a bag of fabric and an unlabeled jug. You want useful material, not a surprise.",
        "hook": "How do you tell a useful material from a walk-away item?",
        "objectives": [
            "Tell metal, wood, glass, plastic and fabric apart by look and feel.",
            "Name the signs that mean leave an item where it is.",
            "Wear gloves and wash hands after handling dirty salvage.",
        ],
        "steps": [
            _mc("Which group lists only materials that are usually easy to clean and reuse?", ["Metal, glass, solid wood and hard plastic", "Swollen batteries, paint cans and aerosol cans", "Chemical jugs and propane cylinders"], "Metal, glass, solid wood and hard plastic", "Hard, non-porous materials can be washed and dried. Hazmat items need a separate safe route.", "Pick the group with no hazardous items."),
            _tf("Wearing gloves and washing your hands after sorting dirty salvage lowers the risk of cuts and germs.", True, "Gloves protect against sharp edges and dirt; washing hands afterward stops germs from spreading to food and your face.", "Think about what gloves and soap do."),
            _sc("You find an unlabeled plastic jug with liquid inside on the curb. What do you do?", "Leave it alone and do not open, smell or carry it", "Open the cap and smell it to identify the liquid", "Pour it in the gutter and keep the jug", "Unknown liquid may be fuel, chemical or waste. Never open or smell it; keep others away and call local authorities or household hazardous waste.", "Choose the option that does not touch the unknown liquid."),
            _ord("Put these safe material-identification steps in order.", ["Look at the item from a distance for labels and damage", "Put on gloves and check the material by touch only if safe", "Sort clean safe items into material bins and wash hands"], "Look first, touch only when safe, then sort and wash up.", "Check for danger before your hands get close."),
        ],
        "order": ["Look at the item from a distance for labels and damage", "Put on gloves and check the material by touch only if safe", "Sort clean safe items into material bins and wash hands"],
        "final": _final("A box on the curb is split and white powder is spilling out. What is the safest first move?", "Do not touch or sweep it; keep people and pets away and call the local council or emergency service for advice", "Scoop it into a bag for later sorting", "Hose it into the storm drain", "You cannot know a spilled powder by looking. Leave it alone, keep others away and get local advice."),
        "principles": ["Look for labels and damage before you touch.", "Hard, non-porous materials are easiest to clean and reuse.", "Unknown liquids, powders and leaking containers are walk-away items."],
    },
    "recycling-reduce-reuse-recycle": {
        "story": "The kitchen bin is full of pizza boxes, plastic bags, a greasy foil tray and a dead battery. You want the recycling load to actually get recycled.",
        "hook": "What is the first choice in the waste hierarchy?",
        "objectives": [
            "Put reduce and reuse before recycling and disposal.",
            "Keep recyclables clean and dry and check local rules.",
            "Keep tanglers, food, batteries and chemicals out of the recycling bin.",
        ],
        "steps": [
            _mc("What order does EPA's waste hierarchy teach?", ["Reduce and reuse first, then recycle and compost, then disposal", "Recycle first, then buy new", "Burn or bury first"], "Reduce and reuse first, then recycle and compost, then disposal", "EPA ranks source reduction and reuse above recycling, and disposal last.", "Prevention comes before recycling."),
            _tf("A plastic bag or string of lights can jam recycling sorting machines, so keep tanglers out of the recycling bin.", True, "EPA and state guides call these items tanglers. They wrap around sorting gears and can force a whole plant to stop.", "Picture a cord wrapped around gears."),
            _ord("Put these recycling-right steps in order.", ["Check your local program's accepted list", "Rinse and dry the accepted item", "Place it loose in the recycling bin, not in a bag"], "Check local rules first, then clean and dry, then place it loose in the bin.", "Local rules decide what is accepted."),
            _sc("You are not sure whether a plastic tub is accepted in your curbside recycling. What is the right choice?", "Check your local recycling rules; if it is not clearly accepted, put it in the trash", "Put it in the recycling bin and hope for the best", "Hide it inside a pizza box", "EPA says 'when in doubt, throw it out' because wishful recycling can spoil a whole load.", "Choose the option that protects the recycling load."),
        ],
        "order": ["Check your local program's accepted list", "Rinse and dry the accepted item", "Place it loose in the recycling bin, not in a bag"],
        "final": _final("Your recycling bin has a dead lithium-ion battery, a greasy pizza box bottom and a plastic bag in it. What is the best fix?", "Take out the battery for a battery drop-off, put the greasy liner in the trash, keep the plastic bag out, and recycle the clean box top", "Leave all three in the bin so the plant sorts them out", "Put the battery in the trash and leave the rest", "Batteries can start fires in recycling, grease spoils paper recycling and bags jam machines. Each item needs the right route."),
        "principles": ["Reduce and reuse come before recycling.", "Check local rules and keep recyclables clean, dry and loose.", "When in doubt, throw it out; keep batteries and tanglers out."],
    },
    "scavenging-clean-decontaminate": {
        "story": "A sturdy shelf, a plastic crate and an old cushion came from a damp garage. One looks moldy. Before they come into the house, they need a cleaning plan.",
        "hook": "When can a dirty item be cleaned, and when should it be thrown away?",
        "objectives": [
            "Wash hard, non-porous items with soap and water and dry them fully.",
            "Discard porous items that are moldy or soaked.",
            "Wear gloves, eye protection and an N95 respirator for mold or dust, and never mix cleaners.",
        ],
        "steps": [
            _mc("How do you clean mold off a hard surface such as a plastic crate?", ["Scrub with detergent and water, then dry it completely", "Paint over it to seal it in", "Leave it in a dark corner to dry slowly"], "Scrub with detergent and water, then dry it completely", "EPA says scrub mold off hard surfaces with detergent and water and dry completely. Painting over mold does not stop it.", "Think soap, water and drying."),
            _tf("A moldy foam cushion or carpet padding can usually be cleaned and reused safely.", False, "EPA says absorbent or porous materials may have to be thrown away because mold can fill tiny spaces and may be impossible to remove completely.", "Think about what soaks up moisture."),
            _ord("Put these cleaning steps in order for a safe hard item.", ["Put on gloves, eye protection and fresh air", "Wash with detergent and water and scrub off visible mold", "Rinse, dry completely and isolate any porous item for discard"], "Protect yourself, wash and scrub, then dry fully and discard what cannot be cleaned.", "Protection first, drying last."),
            _sc("You find a bottle of bleach and a bottle of ammonia cleaner beside your cleaning bucket. What do you do?", "Use one cleaner only and never mix them; open a window or work outside", "Mix them to make a stronger cleaner", "Pour both in a bucket and close the door", "Mixing bleach and ammonia makes toxic vapors. CDC says never mix bleach with ammonia or any other cleaner.", "Choose the option with no mixing."),
        ],
        "order": ["Put on gloves, eye protection and fresh air", "Wash with detergent and water and scrub off visible mold", "Rinse, dry completely and isolate any porous item for discard"],
        "final": _final("A salvaged wooden table has light surface mold, and a salvaged sofa cushion is soaked and moldy. What is the best plan?", "Clean the table with detergent and water, dry it fully, and discard the moldy cushion", "Clean both with bleach and keep them", "Leave both in the sun for an hour and bring them in", "Hard surfaces can be scrubbed and dried. Porous items like cushions may hold mold and should be discarded."),
        "principles": ["Wash hard surfaces with detergent and water, then dry fully.", "Discard porous items that are moldy or soaked.", "Use PPE and fresh air, and never mix cleaners."],
    },
    "scavenging-test-before-reuse": {
        "story": "A lamp, a small fan and a clamp came out of a free box. Before any of them goes into your home, you want a quick safety check.",
        "hook": "What damage signs take a reused item out of service?",
        "objectives": [
            "Inspect cords, plugs, casings and locks before reuse.",
            "Replace damaged cords or retire the item; never tape a bad cord.",
            "Test low-voltage items only with a meter checked on a known source.",
        ],
        "steps": [
            _mc("You find a lamp with a cord that is cracked and taped in two places. What is the safe choice?", ["Replace the cord with the correct part or retire the lamp", "Use it as is because the tape covers the crack", "Wrap it with more tape and run it under a rug"], "Replace the cord with the correct part or retire the lamp", "CPSC says replace damaged cords, do not tape them, and never run cords under rugs where they can overheat.", "Choose the option that removes the damage."),
            _tf("A plug that feels hot while in use is a warning sign that the cord or outlet may be overloaded or damaged.", True, "CPSC says hot plugs and sockets often mean poor connections or a cord carrying too much load, and can start a fire.", "Heat is a warning."),
            _ord("Put these inspection steps in order before reusing an electrical item.", ["Unplug the item and look for cracks, cuts or missing pins", "Check the casing, switch and lock for damage", "Tag it safe, repair or retire; test low-voltage items only after the visual check"], "Always unplug and look first, then check the casing, then decide safe, repair or retire.", "No power while you inspect."),
            _sc("A salvaged multimeter looks fine but you want to test a small battery. What should you do first?", "Check the meter and leads on a known good low-voltage battery before trusting a reading", "Touch the probes to a wall outlet to check the meter", "Skip the check because the meter is new to you", "A meter can give false readings if its fuse, battery or leads are bad. Verify on a known source and stay low-voltage.", "Choose the option that checks the tool safely."),
        ],
        "order": ["Unplug the item and look for cracks, cuts or missing pins", "Check the casing, switch and lock for damage", "Tag it safe, repair or retire; test low-voltage items only after the visual check"],
        "final": _final("A salvaged fan runs, but the plug has one bent pin and the cord is warm near the plug. What do you do?", "Stop using it, unplug it and retire or repair it properly with the correct cord and plug", "Straighten the pin with pliers and keep using it", "Run it on a higher setting to cool the plug", "Bent pins and warm plugs point to damaged connections and heat. That is a stop line: retire or repair properly."),
        "principles": ["Unplug and inspect before any reuse.", "Replace damaged cords and plugs; never tape or bend them.", "Test only low-voltage items with a meter checked on a known source."],
    },
    "scavenging-sort-and-store": {
        "story": "Your salvaged parts shelf is a mix of screws, cloth, paint, a taped battery and a dusty jar. You want a workshop corner that stays dry, safe and easy to use.",
        "hook": "Why should batteries and chemicals stay out of general salvage bins?",
        "objectives": [
            "Keep dry, labeled bins for material types.",
            "Store batteries, fuel and chemicals apart and in proper containment.",
            "Keep salvage off the floor and away from children and pets.",
        ],
        "steps": [
            _mc("Where should a spent lithium-ion battery wait before you take it to a collection point?", ["In non-flammable material such as a plastic container with sand or cat litter, away from other batteries", "Loose in a metal tin with other batteries", "In a paper bag on the kitchen counter"], "In non-flammable material such as a plastic container with sand or cat litter, away from other batteries", "EPA's damaged-battery tip sheet says tape terminals, store batteries separately in non-flammable material and choose a plastic container, not metal.", "Think non-flammable and separate."),
            _tf("It is safe to store paint, fuel and weed killer on the same open shelf as food containers if the lids are tight.", False, "Household chemicals and fuel can leak or give off fumes. Keep them in labeled original containers, out of reach of children and pets, and never near food.", "Think leaks and fumes."),
            _ord("Put these storage setup steps in order.", ["Pick a dry, ventilated spot off the floor", "Add labeled bins and a separate sealed tub for hazardous items", "Store materials by type and keep a local disposal list nearby"], "Dry spot first, then labeled bins and hazard containment, then sort and post the disposal list.", "Start with the place, then the containers."),
            _sc("You find a clear glass jar that smells of paint thinner. What do you do?", "Keep it in a labeled sealed tub for household hazardous waste; never use the jar for food", "Wash it and use it for pickles", "Put it in the recycling bin", "Glass does not forget chemicals. Never reuse a chemical container for food; route it to household hazardous waste.", "Choose the option that keeps chemicals out of food and recycling."),
        ],
        "order": ["Pick a dry, ventilated spot off the floor", "Add labeled bins and a separate sealed tub for hazardous items", "Store materials by type and keep a local disposal list nearby"],
        "final": _final("A shelf holds a leaking paint can, a loose propane canister and a box of nails. What is the best plan?", "Keep people away, move the nails to a labeled bin, and route the leaking paint and propane canister through household hazardous waste", "Wipe the paint with a rag and stack the canister with the nails", "Put the canister in the trash and keep the paint for later", "Unknown or leaking chemicals and pressurized canisters need a proper disposal route. Keep them apart from sharp nails and general salvage."),
        "principles": ["Dry, labeled bins off the floor keep salvage usable.", "Keep batteries, fuel, chemicals and pressurized containers apart.", "Never reuse chemical containers for food or water."],
    },
    "scavenging-hazard-walkaway": {
        "story": "A shed clean-out turns up a puffy phone battery, an old microwave, a peeling window frame, a rusty propane can, a paint can and a box of dusty ceiling tiles. You need to know which items to touch and which to leave.",
        "hook": "Which found item is safe to pick up, and which needs a professional?",
        "objectives": [
            "Name the nine common salvage hazards.",
            "Use the hazard, recognize, safe path and stop line for each.",
            "Keep yourself and others away from items that need proper disposal.",
        ],
        "steps": [
            _mc("You find a phone battery that looks puffy and swollen. What is the hazard and the safe first step?", ["It can catch fire; do not charge or press it, keep it away from flammables in non-flammable storage and call household hazardous waste", "It just needs charging; plug it in", "It is safe to put in the kitchen trash"], "It can catch fire; do not charge or press it, keep it away from flammables in non-flammable storage and call household hazardous waste", "A swollen lithium-ion battery is damaged and can catch fire. EPA says never trash it, separate it and use non-flammable storage until collection.", "Think fire risk and special collection."),
            _tf("You can tell whether old pipe insulation contains asbestos just by looking at it.", False, "EPA and state health guides say you generally cannot tell by looking unless it is labeled; treat suspect material as asbestos and leave it alone.", "Age and look are not proof."),
            _ord("Put these walk-away steps in order for a damaged or unknown item.", ["Stop and do not touch, open or smell it", "Keep people and pets away and cover or contain the area if safe", "Call local household hazardous waste, the supplier or emergency services for advice"], "Stop, protect others, then call for the right route.", "Your hands stay away while you get advice."),
            _sc("A microwave and an old fridge sit in the shed. What is the safe way to handle them?", "Do not open their panels or cut any lines; use retailer take-back, municipal pickup or a qualified technician", "Remove the microwave casing to look for copper", "Cut the fridge line to let the gas out before scrapping", "Microwaves can hold a dangerous capacitor charge and fridges hold refrigerant. Both are stop-line items for beginners.", "Choose the option that leaves sealed units sealed."),
        ],
        "order": ["Stop and do not touch, open or smell it", "Keep people and pets away and cover or contain the area if safe", "Call local household hazardous waste, the supplier or emergency services for advice"],
        "final": _final("You are sorting a garage and find a dented propane cylinder, a can of mystery liquid and a box of crumbling white board. What is the best first plan?", "Leave all three untouched, keep others away, and call household hazardous waste or the supplier for directions", "Take them to the recycling center yourself today", "Open the liquid to see what it is and bag the board", "Cylinders, unknown liquids and crumbling board can all hurt you. Stop, keep others away and get expert routing."),
        "principles": ["Hazard first: stop, recognize and keep people away.", "Use the safe path only when one exists for your level.", "When in doubt, walk away and call a professional or proper disposal program."],
    },
    "repair-cords-and-casings": {
        "story": "A second-hand heater has a cord with a split jacket and a plug with a missing grounding pin. A friend says tape will fix it. You know better.",
        "hook": "What do you do with a damaged cord or casing?",
        "objectives": [
            "Unplug and inspect cords, plugs and casings before use.",
            "Replace damaged cords with the right part or retire the item.",
            "Keep fixed wiring and mains repairs for a qualified electrician.",
        ],
        "steps": [
            _mc("A plug has a broken-off grounding pin on a three-prong cord. What is the safe fix?", ["Replace the plug or cord with the correct grounded part, or retire the item", "Force it into a two-slot outlet with an adapter", "Snip off the third prong neatly"], "Replace the plug or cord with the correct grounded part, or retire the item", "USFA says never force a three-prong cord into a two-slot outlet, and CPSC says never trim or alter plug blades.", "Never change a safety pin."),
            _tf("Electrical tape makes a deeply cut or cracked cord safe to keep using.", False, "CPSC says never make inadequate repairs such as taping damaged insulation. Deep cuts, exposed wires or a cord that bends at the damage need replacement.", "Tape does not restore insulation."),
            _ord("Put these cord inspection steps in order.", ["Unplug the item from the outlet by pulling the plug", "Check the plug, strain relief and full cord for cracks, heat or exposed wire", "Replace the cord with the correct part or tag the item out of service"], "Unplug, inspect the whole cord and plug, then replace or retire.", "Unplug before looking closely."),
            _sc("A casing on a lamp is cracked and the switch is loose. What do you do?", "Stop using it; repair with the maker's part only if you can do it safely, otherwise replace the lamp", "Push the switch back in with a screwdriver while it is plugged in", "Glue the crack and cover it with tape", "Loose switches and cracked casings expose live parts. Unplug, repair properly with the right part or retire the item.", "Pick the option that respects the live parts."),
        ],
        "order": ["Unplug the item from the outlet by pulling the plug", "Check the plug, strain relief and full cord for cracks, heat or exposed wire", "Replace the cord with the correct part or tag the item out of service"],
        "final": _final("You want to fix the damaged cord on a second-hand heater. What is the safest plan?", "If the heater is otherwise sound, fit the exact manufacturer cord and plug, or have a qualified person do it; otherwise retire the heater", "Tape the split and add a higher fuse", "Use an extension cord to bypass the damaged plug", "A heater is a high-load appliance. Use the exact maker part or qualified help; never tape, bypass or upsize the protection."),
        "principles": ["Unplug before inspecting any cord or casing.", "Replace damaged cords and plugs; never tape, trim or bend them.", "Fixed wiring and mains repairs belong to a qualified electrician."],
    },
    "scavenging-hazard-batteries": {
        "story": "A drawer holds old phone batteries, a power-tool pack with a dent and a box of mixed AA cells. One lithium pack is puffy. You need the safe route for each one.",
        "hook": "What makes a battery a walk-away hazard?",
        "objectives": [
            "Keep all batteries out of household trash and recycling.",
            "Tape terminals and store damaged batteries in non-flammable material.",
            "Route batteries to a collection point and never open a battery pack.",
        ],
        "steps": [
            _mc("According to EPA, what should you do with a swollen lithium-ion battery?", ["Do not charge or press it; keep it away from flammables in non-flammable storage and contact household hazardous waste", "Charge it fully to see if it recovers", "Put it in the trash so it is out of the house"], "Do not charge or press it; keep it away from flammables in non-flammable storage and contact household hazardous waste", "EPA's damaged-battery guidance says never trash damaged batteries, keep them separate in non-flammable material and coordinate with household hazardous waste.", "Swollen means damaged."),
            _tf("Taping the exposed terminals of a lithium battery or bagging each battery separately lowers the risk of a fire during collection.", True, "EPA says tape terminals with non-conductive tape or place each battery in its own plastic bag to stop them from shorting against each other or metal.", "Think about short circuits."),
            _ord("Put these battery handling steps in order.", ["Check each battery for swelling, cracks or leaks", "Tape the terminals or bag each battery separately", "Take batteries to a battery drop-off or household hazardous waste site"], "Inspect first, isolate the terminals, then route to a collection point.", "Check, insulate, then deliver."),
            _sc("A friend wants to take apart a laptop battery pack to get the cells for a project. What do you say?", "Stop and do not open the pack; damaged or shorted cells can catch fire and the pack needs a recycling route", "Go ahead, but do it on a wooden table", "Cut the case open with scissors first", "Never open or cut a lithium battery pack. Damaged cells can short and catch fire; recycle the pack intact at a battery or electronics drop-off.", "Choose the option that keeps the pack closed."),
        ],
        "order": ["Check each battery for swelling, cracks or leaks", "Tape the terminals or bag each battery separately", "Take batteries to a battery drop-off or household hazardous waste site"],
        "final": _final("You find a power-tool battery on the curb with a crack and a faint hiss. What is your first move?", "Do not pick it up; keep people away from the fire risk and call local household hazardous waste or emergency services for advice", "Put it in your backpack and take it home", "Toss it in the nearest trash bin", "A cracked or hissing lithium pack is a fire risk. Leave it, keep others away and call for expert collection."),
        "principles": ["Batteries never go in trash or recycling.", "Tape terminals, bag separately and use non-flammable storage for damaged batteries.", "Never open, cut, crush or charge a damaged battery."],
    },
}

RECYCLING_LESSONS.update({
    "scavenging-hazard-capacitors-refrigerants": {
        "story": "A curbside pile has an old microwave, a mini fridge and a window air conditioner. Someone wants to take them apart for copper and parts.",
        "hook": "Why is unplugging not enough for these appliances?",
        "objectives": [
            "Explain why capacitors stay dangerous after power is removed.",
            "Explain why refrigerant must be recovered by proper equipment.",
            "Choose take-back, municipal pickup or a qualified technician instead of opening sealed units.",
        ],
        "steps": [
            _mc("Why can a microwave or power supply still shock you after it is unplugged?", ["Capacitors can hold a dangerous charge after power is removed", "The metal case stores electricity from the room", "It cannot; unplugging always makes it safe"], "Capacitors can hold a dangerous charge after power is removed", "OSHA requires capacitors to be discharged and treated as energized, and safety guides warn that stored charge can remain after shutdown.", "Think stored charge, not wall power."),
            _tf("It is legal and safe for anyone to let refrigerant escape from a fridge or air conditioner before scrapping it.", False, "EPA Section 608 prohibits knowingly venting refrigerants during service, repair or disposal. Use a qualified technician or a proper take-back route.", "Refrigerant release is regulated."),
            _ord("Put these safe appliance-routing steps in order.", ["Leave the sealed unit closed and do not unplug lines or panels", "Ask the retailer about take-back or call municipal bulky pickup", "Send the unit to a qualified technician or certified scrap handler who recovers refrigerant"], "Keep it sealed, ask about take-back, then use a qualified route that recovers refrigerant.", "No opening, then the right pickup."),
            _sc("A friend plans to cut the copper lines on an old fridge for scrap. What is the safest response?", "Do not cut the lines; keep the fridge intact and use retailer take-back, municipal pickup or a qualified technician", "Cut slowly so the gas leaks out slowly", "Unplug it for an hour first, then cut", "Refrigerant lines must stay sealed. EPA prohibits venting and a qualified technician handles recovery before scrapping.", "Choose the option that keeps the circuit sealed."),
        ],
        "order": ["Leave the sealed unit closed and do not unplug lines or panels", "Ask the retailer about take-back or call municipal bulky pickup", "Send the unit to a qualified technician or certified scrap handler who recovers refrigerant"],
        "final": _final("You find a free microwave and window air conditioner on the curb. What is the best plan?", "Take them whole to a municipal electronic or scrap collection that handles capacitors and refrigerant properly, or call a qualified technician", "Open the microwave to check the capacitor and cut the AC line for copper", "Put both in the household recycling bin", "Both units hold hazards a beginner cannot make safe. Keep them whole and use a proper collection route."),
        "principles": ["Capacitors can stay charged after unplugging: never open the unit.", "Refrigerant must be recovered, never vented or cut loose.", "Use retailer take-back, municipal collection or a qualified technician."],
    },
    "scavenging-hazard-building-materials": {
        "story": "A renovation pile has old window frames with chipped paint, a sheet of textured ceiling board, pipe wrap and crumbly insulation. The house was built in 1962.",
        "hook": "Why can't you tell lead paint or asbestos apart by looking?",
        "objectives": [
            "Use the pre-1978 lead-paint rule and assume lead until tested.",
            "Treat crumbling insulation, pipe wrap, ceiling texture and old shingles as possible asbestos.",
            "Leave suspect materials intact and get a certified inspector or contractor.",
        ],
        "steps": [
            _mc("A home was built in 1962 and has peeling paint on old wooden trim. What is the safest assumption?", ["The paint may contain lead until a certified inspector tests it; do not dry sand or scrape it", "The paint is safe because it is old", "Only bright-colored paint contains lead"], "The paint may contain lead until a certified inspector tests it; do not dry sand or scrape it", "EPA says homes built before 1978 may have lead-based paint, the older the home the more likely it is, and dry sanding or scraping makes dangerous dust.", "Think about the year the home was built."),
            _tf("Dusting, sweeping or dry-vacuuming debris that may contain asbestos is a safe cleanup method.", False, "CPSC and EPA say do not dust, sweep or vacuum debris that may contain asbestos. Those actions lift tiny fibers into the air; use only trained asbestos contractors or wet methods as directed.", "Dry sweeping lifts fibers into the air."),
            _ord("Put these old-material safety steps in order.", ["Assume old paint, pipe wrap and ceiling board may contain lead or asbestos", "Do not cut, sand, scrape or sweep them; cover or leave them intact", "Call a certified lead or asbestos inspector for testing and renovation"], "Assume the hazard, do not disturb it, then call a certified professional.", "Leave it intact before you call."),
            _sc("You find a box of crumbling pipe wrap in an old basement. What do you do?", "Do not touch, break or sweep it; keep people out and call an asbestos professional", "Bag it quickly and put it in the trash", "Vacuum it with a shop vacuum so the floor is clean", "Crumbling pipe wrap may contain asbestos. Leave it alone, keep people away and call a trained professional.", "Choose the option that does not disturb it."),
        ],
        "order": ["Assume old paint, pipe wrap and ceiling board may contain lead or asbestos", "Do not cut, sand, scrape or sweep them; cover or leave them intact", "Call a certified lead or asbestos inspector for testing and renovation"],
        "final": _final("You want to salvage old window trim from a pre-1978 house for a garden project. The paint is chipped. What is the best plan?", "Do not strip or sand it; have it tested by a certified inspector, and use wet wiping and containment only as directed, hiring certified help for renovation", "Sand it outdoors so the dust blows away", "Scrape it over a trash can and paint over the rest", "Chipped old paint can be lead paint. Sanding and scraping spread lead dust; testing and certified lead-safe work protect you."),
        "principles": ["Pre-1978 homes may have lead paint: assume lead and test.", "Treat old pipe wrap, insulation, ceiling texture and shingles as possible asbestos.", "Never sand, scrape, sweep, cut or break suspect materials; call a certified professional."],
    },
    "scavenging-hazard-chemicals-tanks-mold": {
        "story": "A garage corner holds a rusty propane canister, an unlabeled jug with amber liquid, a dented aerosol can and a moldy mattress. Each one needs a clear, safe route.",
        "hook": "What do the words on a chemical label tell you?",
        "objectives": [
            "Recognize household hazardous waste by label words and never reuse its containers for food or water.",
            "Route damaged, rusty or fire-damaged cylinders and aerosol cans to household hazardous waste or the supplier.",
            "Clean small mold areas safely and get help for large or hidden mold.",
        ],
        "steps": [
            _mc("Which label words mean a product is household hazardous waste and needs special disposal?", ["Danger, poison, flammable, corrosive or toxic", "Fresh, natural or gentle", "Family size or new scent"], "Danger, poison, flammable, corrosive or toxic", "State and EPA guides say to look for words like caution, warning, danger, poison, flammable, reactive, corrosive or toxic and take those items to a household hazardous waste site.", "Look for warning words on the label."),
            _tf("A corroded, rusty or fire-damaged propane cylinder can be refilled if the valve still turns.", False, "PERC and transport rules say never use a damaged cylinder or one that has been in a fire, and a cylinder with rust, damage or a defective valve may not be refilled. Use supplier or household hazardous waste disposal.", "Damage means out of service."),
            _ord("Put these chemical-container steps in order.", ["Read the label and keep the container upright and closed", "Do not open unknown liquids or mix products; keep them away from children", "Take labeled items to household hazardous waste and never reuse the container for food or water"], "Identify, keep contained and separate, then take to household hazardous waste.", "Read first, never mix."),
            _sc("A salvaged mattress from a flooded room is covered in mold. What is the best choice?", "Discard it; porous items like mattresses and carpet may hold mold and cannot be cleaned fully", "Spray it with bleach and put it in a spare bedroom", "Paint over the mold and cover it with a sheet", "EPA says porous materials may have to be thrown away. Mattresses and upholstery cannot be reliably cleaned of mold.", "Choose the option that removes the porous moldy item."),
        ],
        "order": ["Read the label and keep the container upright and closed", "Do not open unknown liquids or mix products; keep them away from children", "Take labeled items to household hazardous waste and never reuse the container for food or water"],
        "final": _final("You find a rusty propane canister, an unlabeled jug and a moldy rug. What is the best first plan?", "Do not open or empty anything; keep them apart from people and call household hazardous waste or the propane retailer for each item's route", "Pour the jug down the drain and put the canister in the trash", "Use the jug for water and burn the rug", "Unknown liquid, a damaged cylinder and a moldy porous rug each need a safe disposal route. Never empty, burn or reuse them."),
        "principles": ["Read labels; never open, smell or mix unknown products.", "Never reuse chemical or fuel containers for food or water.", "Never trash, puncture or refill a damaged cylinder; small mold can be cleaned, porous or large mold needs discard or a professional."],
    },
    "scavenging-hazard-e-waste": {
        "story": "The curb has a flat-screen TV, an old CRT monitor, a box of old phones and a laptop with a swollen battery. You want to keep data and hazards out of the trash.",
        "hook": "What is inside old screens that makes them special waste?",
        "objectives": [
            "Choose donate, repair or certified recycling for electronics.",
            "Remove personal data and batteries before recycling where possible.",
            "Keep screens, CRTs and battery cases whole and send them to a certified electronics recycler.",
        ],
        "steps": [
            _mc("What does EPA say about old CRT televisions and monitors?", ["They contain lead in the glass and should be reused, repaired or sent to a certified recycler, never broken", "They are ordinary trash once the cord is cut", "They are safe to smash for the metal frame"], "They contain lead in the glass and should be reused, repaired or sent to a certified recycler, never broken", "EPA says CRT funnel glass contains lead and CRTs need careful reuse or repair, then recycling. Never break the glass.", "Think lead in the glass."),
            _tf("Before donating or recycling a laptop or phone, EPA recommends deleting all personal information and removing batteries where possible.", True, "EPA's electronics donation and recycling guidance says delete personal data and remove batteries because they may need separate recycling.", "Protect your data and the collector."),
            _ord("Put these e-waste steps in order.", ["Back up and delete personal data from the device", "Remove batteries that the maker says come out, and keep a swollen battery separate", "Take working items for donation or repair; send the rest to a certified recycler (R2 or e-Stewards)"], "Clear data, separate batteries, then choose donation, repair or a certified recycler.", "Data first, then batteries, then the route."),
            _sc("A CRT monitor from the 1990s is sitting in a box. What is the safe plan?", "Keep the glass whole and take it to a certified electronics recycler or local e-waste collection", "Break the glass to fit it in the trash bag", "Put it in the curbside mixed recycling", "CRT glass contains lead and can break into sharp pieces. Keep it whole and use a certified e-waste route.", "Choose the route built for old screens."),
        ],
        "order": ["Back up and delete personal data from the device", "Remove batteries that the maker says come out, and keep a swollen battery separate", "Take working items for donation or repair; send the rest to a certified recycler (R2 or e-Stewards)"],
        "final": _final("An old laptop has a swollen battery and personal files. What is the best plan?", "Back up files if possible, do not press or charge the puffing battery, keep the unit dry and take it whole to a certified electronics recycler or battery drop-off", "Pry out the swollen battery with a screwdriver", "Throw the laptop in the trash still closed", "A swollen battery is a fire risk. Do not open or squeeze it; keep the unit whole and use a certified recycler."),
        "principles": ["Donate or repair working electronics first; certified recycling is next.", "Delete personal data and handle batteries separately.", "Never break CRTs, screens or battery cases; never trash e-waste."],
    },
    "scavenging-reuse-pathways": {
        "story": "Four items are on the bench: a steel food can, a clear glass jar that held pickles, a strong wooden pallet and a plastic bucket that held driveway cleaner. Each needs a reuse, repair, recycle or walk-away decision.",
        "hook": "Which found items can safely go back into a food or water job?",
        "objectives": [
            "Choose the safest path: reuse for the original job, repair, upcycle, recycle or disposal.",
            "Use only clean food-grade containers for food and water, and recycle chemical or fuel containers safely.",
            "Keep heat, load, pressure and electrical uses to what the item was made for.",
        ],
        "steps": [
            _mc("Which item is safe to reuse for food storage after a good wash?", ["A clean glass jar that only held pickles", "A plastic bucket that held driveway cleaner", "A jug that held fuel or weed killer"], "A clean glass jar that only held pickles", "Glass jars that held food can be washed and reused for dry food. Chemical containers never become food or water containers.", "Pick the jar that only held food."),
            _tf("A sturdy pallet with an unknown stain and no heat-treatment mark is a good choice for a raised garden bed that will grow food.", False, "Unknown pallets may have been treated with chemicals or spilled on. Use only clearly safe, heat-treated wood marked HT for food gardens, or choose another material.", "Unknown wood may not be safe near food."),
            _ord("Put these reuse decision steps in order.", ["Ask what the item was made for and what it held", "Clean it and check for cracks, damage or contamination", "Choose reuse for the same job, a safe new job, repair, recycling or walk-away disposal"], "First learn what it is and what it held, then clean and check it, then pick the path.", "Original use is the safest bet."),
            _sc("You need a container to store drinking water and you have a clean plastic bucket that held plant fertilizer. What is the right choice?", "Do not use it for drinking water; use a food-grade container and recycle or dispose of the bucket", "Wash it three times and use it", "Leave it in the sun for a day and fill it", "Plastic absorbs chemicals from what it held. Chemical buckets never become drinking-water containers.", "Choose the option that keeps chemicals out of water."),
        ],
        "order": ["Ask what the item was made for and what it held", "Clean it and check for cracks, damage or contamination", "Choose reuse for the same job, a safe new job, repair, recycling or walk-away disposal"],
        "final": _final("You want to reuse an old car battery as a workshop power source and a plastic chemical pail as a rain barrel for a vegetable garden. What is the best advice?", "Walk away from both ideas: take the battery to a battery recycler and do not use the chemical pail for garden water", "Do both, as long as you wash them first", "Use the battery but not the pail", "Lead-acid batteries are hazardous waste and chemical pails can leach residues. Pick a safer route for each item."),
        "principles": ["Original use is the safest reuse.", "Chemical and fuel containers never become food or water containers.", "When an idea touches heat, load, pressure, electricity or food, check it fits before you build."],
    },
    "recycling-disposal-right-answer": {
        "story": "A household has four boxes: one for recycling, one for trash, one for battery and electronics drop-off and one for household hazardous waste. You need the right home for each item.",
        "hook": "When is the trash bin the right answer?",
        "objectives": [
            "Sort items to recycle, household hazardous waste, e-waste or trash.",
            "Explain wishcycling and tanglers.",
            "Use local rules and the waste hierarchy to choose disposal when reuse or recycling is wrong.",
        ],
        "steps": [
            _mc("Why are plastic bags, cords and string lights kept out of the recycling bin?", ["They wrap around sorting gears, so plants call them tanglers and may have to shut down", "They are always made of metal", "They are too heavy for bins"], "They wrap around sorting gears, so plants call them tanglers and may have to shut down", "EPA and local recycling programs say plastic bags and wraps and stringy items like cords and lights jam sorting equipment. Take bags to store drop-offs when local rules allow.", "Think about what wraps around gears."),
            _tf("'Wishcycling' means putting an item in the recycling bin hoping it will be recycled, even though the local program may not accept it.", True, "EPA warns that wishful recycling can cause an entire batch of recyclables to be tossed when unaccepted items contaminate it.", "It is a hopeful guess, not a rule."),
            _ord("Put these bin-choice steps in order.", ["Check the item for food, liquid or a hazard label", "Match it to your local recycling list or the correct special collection", "Keep recyclables clean and dry, or use the trash when in doubt"], "Check contamination first, then check the local list, then bin clean and dry or trash when in doubt.", "Clean and dry comes before the bin."),
            _sc("You have an empty aerosol can, a broken ceramic mug and a dead rechargeable battery. What is the safest sorting plan?", "Follow local rules for the aerosol can, put the broken mug in the trash, and take the battery to a battery drop-off", "Put all three in the mixed recycling", "Put the battery in the trash and the mug in household hazardous waste", "Ceramics are not accepted with glass recycling and can break; batteries need a collection point; aerosol cans need local rule checks. Use the right route for each.", "Choose the plan that sends the battery to a drop-off."),
        ],
        "order": ["Check the item for food, liquid or a hazard label", "Match it to your local recycling list or the correct special collection", "Keep recyclables clean and dry, or use the trash when in doubt"],
        "final": _final("A broken glass baking dish is in one piece. Where should it go?", "Check local glass recycling rules; if the program does not accept it, wrap it safely and put it in the trash", "Put it in the recycling bin with glass jars", "Leave it loose in the trash without wrapping", "Glass dishes have different melting points from containers, and local programs often reject them. Check local rules and wrap sharp glass if it goes in the trash."),
        "principles": ["Check local rules; when in doubt, throw it out.", "Keep recyclables clean, dry and loose; keep tanglers out.", "Batteries, chemicals, paint, pressurized cans and e-waste go to a collection point."],
    },
    "scavenging-upcycle-plan": {
        "story": "You have a solid wooden crate, a length of clean rope and a length of sturdy pipe from safe salvage. You want to build a porch step or a small shelf, not a hazard.",
        "hook": "Which uses are off limits for salvaged material?",
        "objectives": [
            "Write a one-page upcycle plan with material, use, PPE, test and fallback.",
            "Keep salvaged items away from food, fire, overhead loads, pressure and mains electricity.",
            "Test the finished item gently and recycle or dispose of bad parts.",
        ],
        "steps": [
            _mc("What should you check first when planning an upcycle from salvaged parts?", ["What the material held or did before, and whether it is strong enough for the new job", "Only the paint color", "The resale value of the finished item"], "What the material held or did before, and whether it is strong enough for the new job", "A material's history and condition decide whether it is safe to reuse. Chemical, fuel or unknown history is a walk-away risk.", "History and strength come first."),
            _tf("Salvaged wood of unknown origin is fine for a stove shelf directly above a heat source.", False, "Unknown or treated wood can give off fumes or catch fire near heat. Keep salvaged materials away from fire, food and high heat unless you know the material and it is made for that job.", "Think heat and unknown coatings."),
            _ord("Put these upcycle planning steps in order.", ["Write the material history, use and load for the project", "Choose PPE and a small, simple design you can test", "Build, test gently and keep a recycle-or-dispose fallback for bad parts"], "Plan the material and use, choose protection and a simple design, then build and test gently.", "A written plan comes before building."),
            _sc("Your finished crate bench wobbles when you press it gently. What do you do next?", "Stop using it for seating; find the loose or cracked part, fix it properly with the right fastener, or recycle the crate", "Sit on it anyway; it will settle", "Glue the cracks and ignore the wobble", "A load-bearing item that wobbles or cracks is unsafe. Fix it properly with suitable fasteners or choose recycling instead.", "Choose the option that treats wobble as a fault."),
        ],
        "order": ["Write the material history, use and load for the project", "Choose PPE and a small, simple design you can test", "Build, test gently and keep a recycle-or-dispose fallback for bad parts"],
        "final": _final("You want to build a food storage shelf from a stained pallet and a rocket stove from a painted car rim and an old fridge shell. What is the best plan?", "Avoid both as designed: choose clean, known wood for a dry shelf and do not build a stove from unknown coated metal or a fridge shell", "Build both, then test the stove outdoors", "Paint over the stains and rust and use both", "Unknown coatings and fridge liners can release harmful fumes when heated. Pick clean, known materials and do not build combustion projects from them."),
        "principles": ["Check material history and strength before you build.", "No salvaged material for food, fire, overhead load, pressure or mains electricity unless it was made for that use.", "Test gently and keep a recycle-or-dispose fallback."],
    },
    "scavenging-recycling-capstone": {
        "story": "You have twelve well-sorted, clean items and twelve picture cards: a glass jar, a greasy pizza box, a dead AA battery, a swollen phone battery, a rusty propane tank, a paint can, a CRT monitor, a moldy pillow, a clean tarp, a plastic bag, a working table lamp and a cracked lamp cord. Your job is to sort each with a reason.",
        "hook": "Can you give the right path and the reason for each item?",
        "objectives": [
            "Sort items to reuse, repair, recycle, household hazardous waste, e-waste or trash with reasons.",
            "State the stop line for each hazard card.",
            "Run the drill safely and teach one rule back.",
        ],
        "steps": [
            _mc("A clean glass jar and a greasy pizza box are on the sort table. What is the right split?", ["Jar to reuse or glass recycling if local rules accept it; greasy box liner to trash, clean top to recycling", "Both to trash", "Both to recycling with food still inside"], "Jar to reuse or glass recycling if local rules accept it; greasy box liner to trash, clean top to recycling", "Clean jars can be reused or recycled where accepted; food and grease spoil paper recycling, so remove the greasy liner.", "One item is clean, one holds grease."),
            _tf("A real swollen battery or a real paint can should be used as practice items in a group sort drill.", False, "Practice with safe clean items and picture cards only. Real damaged batteries, chemicals, tanks or asbestos never belong in a drill.", "Practice must be safe by design."),
            _ord("Put these recycling capstone drill steps in order.", ["Brief the group on the stop line and lay out clean items and hazard cards", "Sort each item, say the path and give one reason", "Debrief one wrong or unsure call and update the local rules card"], "Brief on safety, sort with reasons, then debrief and fix one gap.", "Set the ground rules before you start."),
            _sc("A drill partner says a moldy pillow and a CRT monitor can both go in the trash bin. What is the correct reply?", "No: the pillow is porous mold and should be discarded as regular trash only if local rules allow, while the CRT needs a certified e-waste route because of lead glass", "Yes, both are fine in the trash", "Both belong in the recycling bin", "Moldy porous items are discarded, while CRTs contain lead and need a certified electronics route, not the trash.", "Choose the reply that gives each item its own route."),
        ],
        "order": ["Brief the group on the stop line and lay out clean items and hazard cards", "Sort each item, say the path and give one reason", "Debrief one wrong or unsure call and update the local rules card"],
        "final": _final("You are asked to lead a household clean-out sort. What is the best plan?", "Make a safe practice sort with clean items and picture cards for hazards, write local disposal contacts, and stop for any real leak, heat or unknown item", "Bring real unknown chemicals and a swollen battery to make it realistic", "Skip the hazard cards because they are less fun", "Real readiness comes from safe practice and clear hazard stop lines, not risky props."),
        "principles": ["Give every item a path and a reason.", "Practice with clean items and picture cards only.", "Debrief one gap, update local rules and teach one rule back."],
    },
})

RECYCLING_FIELD_TASKS: Dict[str, Dict[str, Any]] = {
    "scavenging-identify-materials": {
        "title": "Make a five-material sort tray",
        "steps": [
            "Pick five clean household items: metal, wood, glass, hard plastic and fabric.",
            "Sort them into piles by material and write the first safety check for each.",
            "Gloves on, sort, then wash hands and add one walk-away item to your list.",
        ],
        "tools": ["Clean household items", "Gloves", "Paper and pencil", "Five small boxes or labels"],
    },
    "recycling-reduce-reuse-recycle": {
        "title": "Fix your recycling bin",
        "steps": [
            "Find your local recycling program's accepted list and write it on a card.",
            "Check your bin for tanglers, food, liquids and batteries; remove what does not belong.",
            "Put the card beside the bin and add one reuse habit, such as a refillable bottle.",
        ],
        "tools": ["Local recycling list", "Index card", "Marker", "Clean recyclables"],
    },
    "scavenging-clean-decontaminate": {
        "title": "Set up a small cleaning station",
        "steps": [
            "Choose a ventilated spot with gloves, eye protection, detergent, water and cloths.",
            "Wash one safe hard item, scrub any visible mold and dry it completely.",
            "Put one porous moldy item into a discard bag and wash your hands.",
        ],
        "tools": ["Gloves", "Eye protection", "Detergent", "Cloths", "Discard bag"],
    },
    "scavenging-test-before-reuse": {
        "title": "Run a reuse inspection check",
        "steps": [
            "Unplug three clean items and look for cracks, cuts, heat marks or missing pins.",
            "Check casings, switches and locks, and mark each item safe, repair or retire.",
            "Retire one damaged item by cutting the cord so it cannot be reused by mistake.",
        ],
        "tools": ["Three clean items to inspect", "Inspection checklist", "Gloves", "Tags or tape"],
    },
    "scavenging-sort-and-store": {
        "title": "Set up a safe salvage shelf",
        "steps": [
            "Pick a dry spot off the floor and clear it of food and chemicals.",
            "Add three labeled bins and a separate sealed tub for batteries or hazardous items.",
            "Place a local disposal contact list beside the shelf and store materials by type.",
        ],
        "tools": ["Shelf or pallet", "Three bins", "Labels and marker", "Sealed tub", "Non-flammable material for battery storage"],
    },
    "scavenging-hazard-walkaway": {
        "title": "Make a walk-away hazard poster",
        "steps": [
            "Write the nine hazards on a poster: batteries, capacitors, refrigerants, lead paint, asbestos, fuel and chemicals, pressurized tanks, mold and e-waste.",
            "For each one, write the recognize sign, the safe path if one exists, and the stop line.",
            "Write your local household hazardous waste and emergency numbers at the bottom.",
        ],
        "tools": ["Poster board or paper", "Marker", "Local disposal contact list"],
    },
    "repair-cords-and-casings": {
        "title": "Sweep one room for cord damage",
        "steps": [
            "Unplug each lamp, charger and appliance in one room before inspecting its cord.",
            "Look for cracks, exposed wires, taped repairs, bent pins and warm plugs.",
            "Tag damaged items out of service and plan a maker-approved replacement cord or retirement.",
        ],
        "tools": ["Inspection checklist", "Tags or tape", "Gloves", "Flashlight"],
    },
    "scavenging-hazard-batteries": {
        "title": "Make a battery safety box",
        "steps": [
            "Find a plastic container with a lid that is not metal.",
            "Add sand, cat litter or vermiculite and write BATTERIES on the outside.",
            "Tape the terminals of any spent batteries or bag them separately, and write down the nearest drop-off.",
        ],
        "tools": ["Plastic container with lid", "Sand or cat litter", "Non-metallic tape or bags", "Local drop-off list"],
    },
    "scavenging-hazard-capacitors-refrigerants": {
        "title": "Find the sealed-unit warning labels",
        "steps": [
            "Without opening anything, find the labels on a microwave, fridge, freezer or AC unit.",
            "Write down which units in your home or area hold a capacitor or refrigerant.",
            "Call one local retailer or municipal office and ask how they collect those appliances.",
        ],
        "tools": ["Notebook and pencil", "Phone or local disposal guide"],
    },
    "scavenging-hazard-building-materials": {
        "title": "Make an old-materials map",
        "steps": [
            "Find the year your home or building was built and write it down.",
            "List likely spots: chipped painted trim, pipe wrap, old ceiling texture, insulation and old floor tiles.",
            "Mark each spot leave intact and find one local certified inspector or renovator contact.",
        ],
        "tools": ["Notebook", "Pencil", "Local certified inspector contacts"],
    },
    "scavenging-hazard-chemicals-tanks-mold": {
        "title": "Build a household hazardous waste and mold kit",
        "steps": [
            "Check three product labels and list the ones with caution, warning, danger, poison, flammable, corrosive or toxic.",
            "Find your local household hazardous waste site and write its phone number and hours.",
            "Pack a small kit: gloves, eye protection, N95 respirator, detergent and a sealed discard bag.",
        ],
        "tools": ["Product labels to read (do not open them)", "Notebook", "Gloves", "Eye protection", "N95 respirator", "Sealed bag"],
    },
    "scavenging-hazard-e-waste": {
        "title": "Route one old device safely",
        "steps": [
            "Pick one old device that still works or is only lightly broken.",
            "Back up and delete personal data, and check whether its battery comes out.",
            "Write its route: donate, repair or a certified recycler (R2 or e-Stewards); find one local drop-off.",
        ],
        "tools": ["Old device and charger", "Notebook", "Local e-waste recycler list"],
    },
    "scavenging-reuse-pathways": {
        "title": "Run a four-path sort",
        "steps": [
            "Pick three clean, safe found items: for example a jar, a fabric tote and a wooden board.",
            "For each, write what it is made for, what it held and its safest path: reuse, repair, upcycle, recycle or walk away.",
            "Reject one unsafe idea, such as a chemical bucket for water, and write the reason.",
        ],
        "tools": ["Three clean items", "Notebook", "Pencil"],
    },
    "recycling-disposal-right-answer": {
        "title": "Audit one week of bins",
        "steps": [
            "Make a four-column card: recycle, household hazardous waste, e-waste, trash.",
            "Check your bins for wrong items: batteries, plastic bags, cords, food or chemicals.",
            "Fix two wrong-bin choices and write the local rule that decides each one.",
        ],
        "tools": ["Index card", "Marker", "Gloves", "Local recycling and disposal guide"],
    },
    "scavenging-upcycle-plan": {
        "title": "Write a one-page upcycle plan",
        "steps": [
            "Choose one clean salvaged item and write its history, material and new use.",
            "Add PPE, the simple design, the test you will do and the fallback if a part fails.",
            "Check that the use avoids food, fire, overhead loads, pressure and mains electricity.",
        ],
        "tools": ["Notebook", "Pencil", "Tape measure", "Ruler"],
    },
    "scavenging-recycling-capstone": {
        "title": "Run a 15-minute safe sort drill",
        "steps": [
            "Gather clean safe items and picture cards for hazards, and agree on the stop line and a supervisor.",
            "Sort each item, name its path, give one reason and state the stop line for each hazard card.",
            "Debrief one unsure call, fix the local rules card and teach one rule back to a partner.",
        ],
        "tools": ["Clean household items", "Hazard picture cards", "Six bin labels", "Timer", "Local rules card"],
    },
}

EXTRA_GLOSSARY: List[Dict[str, str]] = [
    {"term": "household hazardous waste", "definition": "Leftover household products that can harm people or the environment, such as paint, fuel, chemicals, batteries and some cleaners. Take them to a local collection point; never pour them down a drain or into the trash."},
    {"term": "e-waste", "definition": "Used electronics such as phones, computers, TVs and monitors. Reuse or repair working items, delete personal data, remove batteries and use a certified recycler."},
    {"term": "cathode ray tube (CRT)", "definition": "The glass screen in older TVs and monitors. The funnel glass contains lead, so keep it whole and send it to a certified electronics recycler."},
    {"term": "lithium-ion battery", "definition": "A rechargeable battery used in phones, laptops, tools and electric vehicles. It can catch fire if crushed, shorted or damaged. Never put it in trash or recycling; tape terminals and use a collection point."},
    {"term": "capacitor", "definition": "A part that stores electric energy. A capacitor can hold a dangerous charge after power is removed, so treat sealed units that contain one as energized and do not open them."},
    {"term": "refrigerant", "definition": "The gas or liquid in fridges, freezers and air conditioners that moves heat. It must be recovered by proper equipment; do not cut lines or let it escape."},
    {"term": "lead-based paint", "definition": "Paint that contains lead, common in homes built before 1978. Sanding, scraping or dry sweeping it makes harmful dust; assume lead until a certified inspector tests it."},
    {"term": "asbestos", "definition": "A mineral fiber used in old insulation, pipe wrap, ceiling texture, shingles and floor tiles. Tiny fibers can cause serious lung disease when disturbed, and you cannot tell by looking."},
    {"term": "mold", "definition": "Fungi that grow on damp materials. Clean small areas on hard surfaces with detergent and water and dry fully; discard porous moldy items and get help for large or hidden mold."},
    {"term": "tangler", "definition": "A long or stretchy item such as a plastic bag, cord, rope or string of lights that wraps around recycling sorting gears and can shut a plant down. Keep tanglers out of the recycling bin."},
    {"term": "wishcycling", "definition": "Putting an item in the recycling bin in the hope that it will be recycled even though the local program may not accept it. It can spoil a whole load; when in doubt, throw it out."},
    {"term": "upcycling", "definition": "Turning a safe salvaged item into something useful without breaking it down into raw material. Check material history, strength and safe uses before you build."},
    {"term": "decontamination", "definition": "Removing dirt, germs, mold or chemicals from an item or surface so it is safe to handle or reuse."},
    {"term": "pressurized cylinder", "definition": "A tank that holds gas under pressure, such as a propane cylinder or aerosol can. Never puncture, incinerate or trash it; damaged or rusty cylinders go to a supplier or household hazardous waste."},
    {"term": "secondary containment", "definition": "A tray, tub or sealed container that holds a leak if the main container fails. Use it for fuels, chemicals and damaged batteries."},
    {"term": "certified electronics recycler", "definition": "An electronics recycler audited by an independent program such as R2 or e-Stewards for safe handling, data security and environmental practice."},
    {"term": "material history", "definition": "What an item was made for and what it held or touched before you found it. Unknown or chemical history makes an item a walk-away risk for food, heat or water uses."},
    {"term": "waste hierarchy", "definition": "The order of waste choices preferred by EPA: reduce and reuse first, then recycle and compost, then disposal."},
]

EXTRA_TOPIC_GLOSSARY: Dict[str, List[str]] = {
    "scavenging-identify-materials": ["salvage", "contamination", "personal protective equipment (PPE)", "sorting"],
    "recycling-reduce-reuse-recycle": ["waste hierarchy", "wishcycling", "tangler", "contamination"],
    "scavenging-clean-decontaminate": ["decontamination", "mold", "personal protective equipment (PPE)", "ventilation"],
    "scavenging-test-before-reuse": ["short circuit", "low-voltage", "multimeter", "personal protective equipment (PPE)"],
    "scavenging-sort-and-store": ["secondary containment", "household hazardous waste", "sorting", "decontamination"],
    "scavenging-hazard-walkaway": ["household hazardous waste", "lithium-ion battery", "asbestos", "mold"],
    "repair-cords-and-casings": ["short circuit", "fire extinguisher", "personal protective equipment (PPE)"],
    "scavenging-hazard-batteries": ["lithium-ion battery", "household hazardous waste", "secondary containment"],
    "scavenging-hazard-capacitors-refrigerants": ["capacitor", "refrigerant", "household hazardous waste"],
    "scavenging-hazard-building-materials": ["lead-based paint", "asbestos", "mold", "personal protective equipment (PPE)"],
    "scavenging-hazard-chemicals-tanks-mold": ["household hazardous waste", "pressurized cylinder", "mold", "ventilation"],
    "scavenging-hazard-e-waste": ["e-waste", "cathode ray tube (CRT)", "certified electronics recycler", "lithium-ion battery"],
    "scavenging-reuse-pathways": ["upcycling", "waste hierarchy", "decontamination", "material history"],
    "recycling-disposal-right-answer": ["wishcycling", "tangler", "household hazardous waste", "waste hierarchy"],
    "scavenging-upcycle-plan": ["upcycling", "material history", "salvage"],
    "scavenging-recycling-capstone": ["wishcycling", "household hazardous waste", "e-waste", "salvage"],
}

HAZARD_GUIDES: Dict[str, Dict[str, Any]] = {
    "lithium_batteries": {
        "id": "lithium_batteries",
        "title": "Lithium-ion batteries",
        "hazard": "Lithium-ion batteries store a lot of energy in a small space. If they are crushed, shorted, overcharged or damaged, they can overheat and catch fire, and fires can spread fast in a bin, truck or home.",
        "recognize": "Look for swelling or puffiness, a cracked or torn case, dents, leaks, hissing, unusual heat, a burnt smell, or a device that will not charge normally.",
        "safe_path": "Keep batteries out of trash and recycling. Tape the terminals with non-conductive tape or bag each battery separately. Store damaged batteries apart from good ones in a plastic container with sand, cat litter or vermiculite, away from flammables, and take them to a battery drop-off or household hazardous waste site. Never open, cut, crush or charge a damaged battery.",
        "stop_line": "Stop and keep people away from any swollen, cracked, leaking, hot or hissing battery. Do not carry it loose or press on it; call household hazardous waste or emergency services for a fire risk.",
        "source_ids": ["epa-damaged-batteries", "epa-li-ion-batteries", "epa-electronics-recycling"],
    },
    "capacitors": {
        "id": "capacitors",
        "title": "Capacitors and stored electrical energy",
        "hazard": "A capacitor can hold a dangerous electric charge after the plug is pulled and the power switch is off. Touching the wrong part inside a microwave, power supply, air conditioner or other sealed unit can cause a severe shock or burn.",
        "recognize": "The danger sits inside sealed units: microwaves, power supplies, chargers, motor drives, air conditioners and appliances with large circuit boards. Warning labels, a high-voltage sticker or a metal can on a circuit board are clues. The unit can look completely dead.",
        "safe_path": "For a beginner, the safe path is to keep the case closed, unplug the unit before handling it on the outside only, and send it whole to a municipal electronic or scrap collection, retailer take-back or a qualified technician. Discharging capacitors is a trained-worker task with proper tools, lockout steps and checks.",
        "stop_line": "Stop: never open the case, touch the circuit board or try to discharge a capacitor yourself. Give the whole unit to a qualified technician or a proper collection point.",
        "source_ids": ["osha-stored-energy", "osha-lockout-tagout"],
    },
    "refrigerants": {
        "id": "refrigerants",
        "title": "Refrigerants in fridges and air conditioners",
        "hazard": "Refrigerant is a gas or liquid under pressure. If a line is cut or a circuit is opened, it can escape, and venting refrigerant is prohibited under Clean Air Act Section 608 because it harms the ozone layer or climate. Pressurized refrigerant can also cause cold burns and displace air in a small space.",
        "recognize": "Refrigerators, freezers, window and central air conditioners, dehumidifiers and heat pumps contain refrigerant circuits. Labels may name the refrigerant. Copper lines, a compressor and coils are part of the sealed circuit.",
        "safe_path": "Keep the unit whole and upright, unplug it if safe to move, and use retailer take-back, municipal bulky pickup or a qualified technician. Recovery equipment and certified technicians handle the refrigerant before the appliance is scrapped.",
        "stop_line": "Stop: never cut, bend, puncture or open refrigerant lines, and never let refrigerant escape. Leave the sealed circuit to a qualified technician or a proper appliance recycling program.",
        "source_ids": ["epa-section608-venting", "epa-appliance-disposal"],
    },
    "lead_paint": {
        "id": "lead_paint",
        "title": "Lead-based paint",
        "hazard": "Dust from lead paint can harm the brain and nervous system, especially in young children. Sanding, scraping, dry sweeping or heating old paint turns it into fine dust you can breathe or spread through a home.",
        "recognize": "Homes built before 1978 may have lead-based paint, and the older the home the more likely it is. Chipped, peeling, chalking or cracking paint on trim, windows, doors and walls is a warning sign. You cannot tell by looking; a certified inspector tests it.",
        "safe_path": "Assume lead until tested. Keep painted surfaces in good condition, wipe sills and floors with damp cloths, cover suspect surfaces and use a certified lead-safe renovator for projects that disturb paint. Small DIY jobs must follow lead-safe containment and cleaning steps, with HEPA vacuuming for dust.",
        "stop_line": "Stop: do not sand, dry scrape, burn or dry sweep old paint, and do not remove it yourself. Hire a certified lead inspector or lead-safe renovator for testing and renovation.",
        "source_ids": ["epa-lead-safe-diy"],
    },
    "asbestos": {
        "id": "asbestos",
        "title": "Asbestos in old building materials",
        "hazard": "Asbestos is a mineral fiber that can split into tiny fibers. When disturbed, the fibers float in the air and can lodge in the lungs, causing serious disease years later.",
        "recognize": "You cannot tell asbestos by looking unless it is labeled. In older buildings, suspect pipe wrap, boiler insulation, attic and wall insulation, textured ceilings and walls, vinyl floor tiles and backing, roofing and siding shingles, and heat-resistant boards around stoves. Crumbling, torn, water-damaged or abraded material is the most dangerous.",
        "safe_path": "Leave intact material alone and check it over time for wear. Do not dust, sweep, vacuum, saw, sand, scrape or cut suspect materials. Wet wiping is only for trained workers; for any sampling, repair or removal, hire a trained and accredited asbestos professional.",
        "stop_line": "Stop: do not touch, break, cut, sweep or vacuum material that may contain asbestos. Call a trained and accredited asbestos inspector or abatement contractor.",
        "source_ids": ["epa-asbestos-home"],
    },
    "fuel_chemical_containers": {
        "id": "fuel_chemical_containers",
        "title": "Fuel and chemical containers",
        "hazard": "Fuel, solvents, cleaners, pesticides and unknown liquids can catch fire, give off toxic fumes, burn skin or poison someone. A reused container can pass those hazards into food, water or a home, and mixing cleaners can make toxic gas.",
        "recognize": "Look for warning words on labels such as caution, warning, danger, poison, flammable, reactive, corrosive or toxic. Danger signs also include stains, bulging or rusting cans, missing caps, fumes, leaks and any unlabeled jug, bottle or jar.",
        "safe_path": "Keep products in their original labeled containers, upright and closed, in secondary containment and out of reach of children and pets. Use up products as directed when possible, take leftovers to household hazardous waste, and never mix products. Never reuse a chemical or fuel container for food or water.",
        "stop_line": "Stop: never open, smell, taste, empty, burn or mix an unknown or fuel container, and never pour it down a drain or into the ground. Keep others away and call household hazardous waste or emergency services for a leak or fumes.",
        "source_ids": ["epa-household-hazardous-waste", "cdc-bleach-safety"],
    },
    "pressurized_tanks": {
        "id": "pressurized_tanks",
        "title": "Pressurized cylinders and aerosol cans",
        "hazard": "A cylinder holds gas under pressure, so damage can turn it into a fast-moving or exploding object, and escaping gas can burn or poison. Aerosol cans can burst in heat, and cylinders can leak flammable gas.",
        "recognize": "Propane cylinders, camping canisters, helium and compressed-gas cylinders, fire extinguishers and aerosol cans. Warning signs are dents, bulges, deep rust, corrosion, a damaged or leaking valve, fire or heat damage, a hiss or a rotten-egg smell, and a cylinder that is expired or unknown.",
        "safe_path": "Keep cylinders upright, valve closed, secured and away from heat and sparks. Transport only small intact cylinders upright with the valve closed. Never refill a single-use cylinder and never repair or modify a valve. Take unwanted or damaged cylinders to household hazardous waste, a propane retailer or the supplier; small empty aerosols follow local rules.",
        "stop_line": "Stop: never use a damaged, rusty, fire-damaged or leaking cylinder, never puncture or trash one, and never refill a single-use cylinder. Keep people away and call the supplier, household hazardous waste or emergency services.",
        "source_ids": ["perc-propane-cylinders", "ecfr-173-301"],
    },
    "mold": {
        "id": "mold",
        "title": "Mold and damp materials",
        "hazard": "Breathing mold spores or touching mold can cause allergies, asthma attacks or infections, especially for people with lung disease, allergies or weak immune systems. Porous items hold mold where cleaning cannot reach.",
        "recognize": "Musty smells, damp spots, water stains, flood damage, visible fuzz or dark patches on walls, wood, fabric, carpet, ceiling tiles or insulation, and items that stayed wet more than a day or two.",
        "safe_path": "Fix the water problem first and dry items within 24 to 48 hours. For a small area (EPA says less than about 10 square feet), wear an N95 respirator, gloves and eye protection, work with fresh air, scrub hard surfaces with detergent and water and dry fully. Discard porous moldy items. Never mix bleach with ammonia or any other cleaner.",
        "stop_line": "Stop and hire an experienced mold professional for areas over about 10 square feet, hidden mold, sewage or flood water, or if anyone has health concerns. Stop at once for breathing trouble and get medical help.",
        "source_ids": ["epa-mold-cleanup", "cdc-mold-cleanup"],
    },
    "e_waste": {
        "id": "e_waste",
        "title": "E-waste: old screens and electronics",
        "hazard": "Old electronics can hold lead in CRT screens, lithium batteries, capacitors and other hazardous parts. Breaking or burning them can release lead dust, start fires or expose personal data.",
        "recognize": "Old CRT televisions and monitors (deep glass screens), flat screens, laptops, phones, printers, cables and small appliances. Clues to a problem are a cracked screen, a swollen or hot battery, a burning smell or a damaged casing.",
        "safe_path": "Reuse or repair working devices first. Back up and delete personal data, remove batteries where the maker says they come out, and send the rest to a certified electronics recycler (R2 or e-Stewards) or a local e-waste collection. Keep screens and batteries whole.",
        "stop_line": "Stop: never break, crush, burn or open CRTs, screens or battery cases. If a device is hot, swollen, smoking or leaking, keep away and call household hazardous waste or emergency services.",
        "source_ids": ["epa-electronics-recycling", "epa-crts"],
    },
}

# Four-part safety explanations: hazard, recognize, safe path, stop line.
# Applied to every topic in scavenging, repair, mechanical, electrical, shelter and survival.
SAFETY_EXPLANATIONS: Dict[str, Dict[str, Any]] = {
    "scavenging-identify-materials": {
        "hazard": "Unknown liquids, powders, batteries, tanks and dusty items can burn, poison or cut you, and a label may be missing or wrong.",
        "recognize": "Look for stains, leaks, swelling, rust, loose powder, smells, missing labels or a container you cannot identify.",
        "safe_path": "Work in good light with gloves, look before touching, keep unknown items closed and separate, and wash hands after sorting clean material.",
        "stop_line": "Stop and keep others away for any leak, smell, powder, swelling or unlabeled container; call household hazardous waste or emergency services.",
    },
    "recycling-reduce-reuse-recycle": {
        "hazard": "The wrong item in a recycling bin can spoil a whole load, jam sorting gears or start a fire in a truck.",
        "recognize": "Food, liquid, plastic bags, cords, batteries, chemicals, hoses and anything not on your local accepted list.",
        "safe_path": "Check local rules, rinse and dry accepted containers, place them loose, and reduce and reuse before recycling.",
        "stop_line": "Stop and use trash or a special collection when unsure; batteries, fuel, chemicals and tanks never go in any household bin.",
    },
    "scavenging-clean-decontaminate": {
        "hazard": "Dirt, germs and mold on salvaged items spread to hands, food and lungs, and mixing cleaners can make toxic gas.",
        "recognize": "Visible mold, a damp or musty smell, caked dirt, flood mud, or a porous item that stayed wet.",
        "safe_path": "Wear gloves, eye protection and an N95 respirator in fresh air, scrub hard surfaces with detergent and water, dry fully, and never mix cleaners.",
        "stop_line": "Stop for mold over about 10 square feet, hidden mold, sewage or flood water, or health concerns; hire an experienced mold professional and never mix bleach with ammonia.",
    },
    "scavenging-test-before-reuse": {
        "hazard": "Damaged cords, plugs, casings and locks can shock or burn you, and a bad meter can give a false safe reading.",
        "recognize": "Cracks, cuts, exposed wire, tape repairs, bent or missing pins, hot plugs, loose switches, or a meter not checked on a known source.",
        "safe_path": "Unplug first, inspect the whole cord and casing, check meters on a known low-voltage source, and replace damaged parts with the correct maker part.",
        "stop_line": "Stop for mains wiring, an opened casing, a burning smell or a damaged heating appliance; retire it or call a qualified electrician.",
    },
    "scavenging-sort-and-store": {
        "hazard": "Leaking chemicals, shorting batteries, sharp scrap and moldy material can hurt people or start a fire when stored together.",
        "recognize": "Stains, smells, swelling, rust, loose caps, sharp edges, damp boxes, or a bin where batteries touch metal.",
        "safe_path": "Use dry labeled bins off the floor, store batteries in non-flammable material apart from metal, keep chemicals in sealed containment, and keep salvage away from food, children and pets.",
        "stop_line": "Stop for leaking containers, hot or swollen batteries, smoke or fumes; move people away and call emergency services or household hazardous waste.",
    },
    "scavenging-hazard-walkaway": {
        "hazard": "Batteries, capacitors, refrigerants, lead paint, asbestos, chemicals, pressurized tanks, mold and e-waste can cause fire, shock, poisoning or lasting lung harm before they look dangerous.",
        "recognize": "Swelling, dents, rust, leaks, hissing, missing labels, chipping old paint, crumbly board, pipe wrap, old screens, damp porous items and sealed appliances.",
        "safe_path": "Stop at a distance, keep others away, and use the specific path named in the hazard guide: collection point, certified recycler, retailer take-back or qualified professional.",
        "stop_line": "Stop and do not touch, open, puncture, burn or carry away any damaged, leaking, swollen or unknown item; call household hazardous waste, the supplier or emergency services.",
    },
    "repair-cords-and-casings": {
        "hazard": "Damaged cords, plugs and casings expose live wires that can shock or start a fire, especially on heaters and appliances.",
        "recognize": "A cracked or split jacket, tape repairs, exposed wire, warm plug, bent or missing pins, loose strain relief, cracked casing or loose switch.",
        "safe_path": "Unplug by the plug, inspect the whole cord and casing, fit the exact maker replacement cord or plug only for a simple allowed repair, and keep cords out from under rugs and doorways.",
        "stop_line": "Stop for deep cuts, exposed conductors, heating appliances with damaged cords or any fixed wiring; retire the item or call a qualified electrician.",
    },
    "scavenging-hazard-batteries": {
        "hazard": "Lithium-ion batteries can catch fire when crushed, shorted, overcharged or damaged, and batteries in trash trucks and recycling plants start real fires.",
        "recognize": "Swelling, a cracked or torn case, dents, leaks, hissing, unusual heat, a burnt smell, or a device that will not charge normally.",
        "safe_path": "Keep batteries out of trash and recycling, tape terminals or bag each battery, store damaged ones apart in non-flammable material, and take them to a battery drop-off or household hazardous waste site.",
        "stop_line": "Stop for any swollen, cracked, leaking, hot or hissing battery: do not press, charge or carry it loose; keep people away and call household hazardous waste or emergency services.",
    },
    "scavenging-hazard-capacitors-refrigerants": {
        "hazard": "Capacitors can hold a dangerous charge after unplugging, and refrigerant under pressure can cause cold burns, displace air and harm the environment when released.",
        "recognize": "Sealed units such as microwaves, power supplies, fridges, freezers and air conditioners; warning labels, high-voltage stickers, copper refrigerant lines and compressors.",
        "safe_path": "Keep sealed units closed and whole, unplug on the outside only, and use retailer take-back, municipal bulky pickup, certified scrap collection or a qualified technician.",
        "stop_line": "Stop: never open the case, touch a circuit board, discharge a capacitor, cut or puncture a refrigerant line, or let refrigerant escape; call a qualified technician or proper collection program.",
    },
    "scavenging-hazard-building-materials": {
        "hazard": "Lead dust and asbestos fibers from old paint, pipe wrap, insulation, ceiling texture and tiles can cause lasting brain, nerve and lung harm when disturbed.",
        "recognize": "Homes built before 1978 for lead paint; chipped or peeling paint; crumbling insulation, pipe wrap, textured ceilings, old floor tiles and heat boards that may contain asbestos. You cannot tell by looking.",
        "safe_path": "Assume lead and asbestos until a certified inspector tests them. Leave suspect material intact, clean painted dust with damp cloths, use a certified lead-safe renovator for paint work and a trained asbestos professional for sampling, repair or removal.",
        "stop_line": "Stop: do not sand, scrape, sweep, vacuum, cut or break suspect materials; call a certified lead or asbestos inspector or contractor.",
    },
    "scavenging-hazard-chemicals-tanks-mold": {
        "hazard": "Fuel, chemicals and unknown liquids can burn, poison or give off toxic fumes; damaged cylinders can explode or leak; mold can trigger allergies and lung problems.",
        "recognize": "Warning words such as danger, poison, flammable, corrosive or toxic; unlabeled or leaking containers; dents, rust or fire damage on cylinders; musty smells and damp porous items.",
        "safe_path": "Keep chemicals closed in original labels and secondary containment, take leftovers to household hazardous waste, keep cylinders upright and intact for supplier take-back or collection, clean only small mold areas with PPE and discard porous moldy items.",
        "stop_line": "Stop: never open, smell, mix, empty or reuse unknown containers; never refill, puncture or trash a damaged cylinder; hire a mold professional for large or hidden mold.",
    },
    "scavenging-hazard-e-waste": {
        "hazard": "Old screens and electronics can hold lead in CRT glass, lithium batteries, capacitors and personal data that can leak or be stolen.",
        "recognize": "Deep CRT televisions and monitors, cracked screens, swollen or hot batteries, damaged cases and devices with personal files still on them.",
        "safe_path": "Reuse or repair working devices, back up and delete personal data, remove batteries where the maker says they do, keep screens and batteries whole, and use a certified recycler or local e-waste collection.",
        "stop_line": "Stop: never break, crush, burn or open CRTs, screens or battery cases; if a device is hot, swollen, smoking or leaking, keep away and call household hazardous waste or emergency services.",
    },
    "scavenging-reuse-pathways": {
        "hazard": "A clever new use can be unsafe when a material held chemicals, is weaker than it looks, or is used for food, heat, load, pressure or electricity.",
        "recognize": "Unknown stains or smells, chemical or fuel labels, thin or cracked parts, rust, mold, and any planned use that changes what the item was made for.",
        "safe_path": "Reuse for the original job first, clean and inspect the item, and pick a safe new job only when the material fits; choose repair, recycling, household hazardous waste or trash when it does not.",
        "stop_line": "Stop: never use chemical or fuel containers for food or water, and do not reuse items for fire, overhead loads, pressure or mains electricity; recycle or dispose of them.",
    },
    "recycling-disposal-right-answer": {
        "hazard": "Wishful recycling can spoil a whole load, and hazardous items in the trash or recycling can hurt workers and start fires.",
        "recognize": "Food or liquid on recyclables, plastic bags, cords, hoses, batteries, paint, chemicals, tanks, e-waste and anything not on the local accepted list.",
        "safe_path": "Check local rules, keep recyclables clean, dry and loose, take batteries and electronics to collection points, take chemicals and tanks to household hazardous waste, and use the trash when in doubt.",
        "stop_line": "Stop and use a special collection for batteries, fuel, chemicals, pressurized cans and e-waste; never put them in a household recycling or trash bin.",
    },
    "scavenging-upcycle-plan": {
        "hazard": "An upcycled item can fail under load, wobble, burn, give off fumes near heat, or carry chemicals into food if the material is wrong.",
        "recognize": "A wobble, crack, creak, unknown coating or stain, or a design that asks salvage to do a job it was not made for.",
        "safe_path": "Write the material history and use, wear PPE, build a simple low-load design from clean known material, and test gently.",
        "stop_line": "Stop: do not use salvage for food, fire, overhead load, pressure or mains electricity, and retire any part that cracks or fails a gentle test.",
    },
    "scavenging-recycling-capstone": {
        "hazard": "A sort drill can turn into a real exposure if damaged batteries, chemicals, tanks, mold or asbestos are used as props.",
        "recognize": "Real leaks, heat, swelling, smells, sharp glass, powder or anything you cannot identify on the practice table.",
        "safe_path": "Practice only with clean safe items and picture cards for hazards, brief the stop line first, and stop the drill for any leak, heat, smell or doubt.",
        "stop_line": "Stop and clear the area for any real hazard; call household hazardous waste or emergency services and never bring a real damaged battery, chemical or tank into a drill.",
    },
    "scavenging-safe-salvage": {
        "hazard": "Salvage piles hide sharp edges, heavy items, unknown liquids and damaged electrical or pressure parts that can cut, crush, shock or poison you.",
        "recognize": "Broken glass, protruding nails, unlabeled containers, bulging batteries, dented tanks and items too heavy to lift safely alone.",
        "safe_path": "Ask permission, wear gloves and eye protection, lift with your legs or a helper, and separate clean safe items from hazards before carrying anything.",
        "stop_line": "Stop for unknown containers, leaks, swollen batteries, tanks or needles; keep others away and call local authorities or household hazardous waste.",
    },
    "scavenging-material-sorting": {
        "hazard": "Mixed piles spread dirt and germs between clean and dirty material and make you reach past sharp or hidden hazards.",
        "recognize": "Food or chemical residue, mold, rust, mixed sharps and containers that cannot be identified.",
        "safe_path": "Sort clean items by material in good light with gloves, keep a separate sealed tub for hazardous items, and wash hands after sorting.",
        "stop_line": "Stop and isolate any leaking, unknown, sharp or powdery item; check the walk-away hazards guide before going further.",
    },
    "scavenging-tool-and-fastener-rescue": {
        "hazard": "Bent, cracked or rusted tools and fasteners can slip, snap or throw metal under load and cause eye or hand injuries.",
        "recognize": "Cracks, deep rust, bent shafts, rounded bolt heads, missing handles and a tool that flexes or wobbles.",
        "safe_path": "Inspect each tool, clean and oil sound metal tools, match fasteners by thread and size by hand, wear eye protection and test repairs gently.",
        "stop_line": "Stop for cracked cutting edges, power tools with damaged cords or any tool that fails a gentle test; retire it.",
    },
    "scavenging-upcycling-project": {
        "hazard": "Salvage of the wrong material, strength or history can fail under load, heat, food contact or weather.",
        "recognize": "Unknown stains or coatings, mold, thin or cracked parts, and a design that wobbles or strains.",
        "safe_path": "Clean and inspect first, use clean known wood and metal for simple low-load projects, wear PPE and test gently.",
        "stop_line": "Stop for food, fire, overhead load, pressure or mains uses and for any cracked or unknown material; recycle or dispose of it.",
    },
    "repair-decision": {
        "hazard": "Repairing the wrong item, or pushing a damaged one back into service, can cause electric shock, fire, cuts or a dangerous structural failure.",
        "recognize": "Burning smell, heat marks, a damaged cord, cracked frame, leaking fluid or a safety part that has failed.",
        "safe_path": "Read the manual, check for recalls, clean and inspect the item, and compare a simple safe repair with replacement.",
        "stop_line": "Stop for mains wiring, fuel or pressure systems, sealed appliances, damaged safety parts or any repair beyond your skill; use a qualified professional.",
    },
    "repair-troubleshooting": {
        "hazard": "Testing a live or unknown system can shock you and make the fault worse.",
        "recognize": "Damaged insulation, water or rust near electrics, a burning smell, leaking fluid or a device that fails the visual check.",
        "safe_path": "Work unplugged and unpowered on low-voltage items only, change one thing at a time and retest on a known source.",
        "stop_line": "Stop and call a qualified electrician or technician for mains, gas, pressure or sealed systems.",
    },
    "repair-parts-manuals": {
        "hazard": "A substitute part of the wrong rating, size or material can overheat, strip threads or fail under load.",
        "recognize": "Different voltage, current or temperature rating, thread pitch or dimensions, or a part that does not fit smoothly by hand.",
        "safe_path": "Use the maker manual and exact or approved equivalent parts, match ratings and thread by hand, and test gently.",
        "stop_line": "Stop for safety-critical parts such as heating elements, fuses, gas or pressure parts and mains components unless the maker gives a clear approved substitute; ask a professional.",
    },
    "repair-maintenance-log": {
        "hazard": "Skipped maintenance hides wear until a part fails hot, sharp or under load.",
        "recognize": "Noise, heat, vibration, leaks, loose fasteners, frayed cords or a missed maintenance date.",
        "safe_path": "Keep a simple log with dates, checks and results; clean, tighten and replace wear parts with correct parts, and retire unsafe equipment.",
        "stop_line": "Stop for brakes, cracked frames, fuel, gas or mains faults; use a qualified professional and record the referral.",
    },
}

SAFETY_EXPLANATIONS.update({
    "mechanical-tool-safety": {
        "hazard": "Hand tools can slip, crack or throw chips and cause eye, hand or foot injuries.",
        "recognize": "Cracked handles, mushroomed chisel heads, loose heads, missing guards or a tool used for the wrong job.",
        "safe_path": "Wear eye protection, secure the work, inspect tools, use the right size and keep hands behind cutting edges.",
        "stop_line": "Stop for cracked cutting edges, damaged power-tool cords or any tool that slips or fails; retire it or use a qualified repair person.",
    },
    "mechanical-bicycle": {
        "hazard": "Brake, tyre, steering or frame failure can throw you into traffic.",
        "recognize": "Worn brake pads, loose bolts, a cracked frame, soft tyres, a bent rim or a chain that slips.",
        "safe_path": "Do a full walk-around before riding, test brakes at walking speed in a safe place and keep bolts snug.",
        "stop_line": "Stop and walk the bike if brakes, frame, steering or wheels fail; a qualified bike shop fixes what you cannot check safely.",
    },
    "mechanical-fasteners": {
        "hazard": "Cross-threaded, mismatched or over-tightened fasteners strip and fail under load.",
        "recognize": "A bolt that binds by hand, wobbles, has a different thread or strips when tightened.",
        "safe_path": "Match thread and size by hand, thread finger-tight first and tighten snugly with the right tool.",
        "stop_line": "Stop for stripped threads, cracked parts or safety-critical joins such as brakes or seats; replace the fastener or get qualified help.",
    },
    "mechanical-troubleshooting": {
        "hazard": "Guessing or forcing a stuck part can shock, cut or damage the machine.",
        "recognize": "Burning smell, heat, leaks, noise, a fuse that keeps blowing or a part that will not move by hand.",
        "safe_path": "Unplug or stop the machine, inspect it unpowered, change one thing at a time and test slowly.",
        "stop_line": "Stop for mains, fuel, pressure, gas or sealed systems and call a qualified technician.",
    },
    "electrical-safety": {
        "hazard": "Mains electricity can shock, burn or kill, and damaged wiring can start a fire.",
        "recognize": "Damaged cords, missing ground pins, warm outlets, burning smell, water near electrics or an unlabeled breaker.",
        "safe_path": "Keep practice low-voltage and unplugged, use a GFCI where appropriate and use a qualified electrician for mains work.",
        "stop_line": "Stop: never open a breaker panel, touch live wires or repair fixed wiring; turn off power at the breaker if safe and call a qualified electrician.",
    },
    "electrical-multimeter": {
        "hazard": "A meter on the wrong range or with bad leads can short a live circuit and shock you, and a bad meter reads falsely.",
        "recognize": "Unknown meter setting, cracked leads, missing safety rating, a blown fuse or a reading that makes no sense.",
        "safe_path": "Use low-voltage only, check the meter on a known battery, select the correct range and keep fingers behind the guards.",
        "stop_line": "Stop for mains voltage, unknown circuits or damaged leads; use a qualified electrician.",
    },
    "electrical-low-voltage-circuits": {
        "hazard": "Even low-voltage circuits can overheat, short and start a fire without the right fuse or wiring.",
        "recognize": "No fuse, wires too thin, hot components, burnt smell or loose connections.",
        "safe_path": "Use the correct fuse, keep wires and connectors tidy, test on a known battery and disconnect power before changes.",
        "stop_line": "Stop for anything mains-powered, heated, wet or smoky; disconnect and call a qualified person.",
    },
    "electrical-troubleshooting-low-voltage": {
        "hazard": "Probing a powered circuit at random can short parts or shock you, and a wrong reading hides the real fault.",
        "recognize": "Burned parts, hot components, smell, a fuse that blows again or a meter not checked on a known source.",
        "safe_path": "Work unpowered, trace one path with a meter checked on a known source, change one part at a time and retest.",
        "stop_line": "Stop for mains, smoke, swollen batteries or heat; disconnect and get qualified help.",
    },
    "survival-shelter": {
        "hazard": "Dampness, cold ground, bad ground and stoves in closed shelters can cause hypothermia, carbon monoxide poisoning or falling limbs.",
        "recognize": "Leaks, musty smell, damp bedding, water running downhill toward you, dead limbs overhead, a glowing stove or headache and dizziness.",
        "safe_path": "Choose high level ground clear of hazards, block wind and rain, add ground insulation, keep a vent open and keep combustion stoves outside.",
        "stop_line": "Stop and get everyone into fresh air, then call emergency services for headache, dizziness, confusion or a stove burning in a closed space.",
    },
    "shelter-heating-carbon-monoxide": {
        "hazard": "Carbon monoxide from fuel heaters, generators, grills or blocked chimneys is invisible, odorless and can kill.",
        "recognize": "Headache, dizziness, nausea, confusion, drowsiness, a CO alarm, soot, backdraft or a blocked flue.",
        "safe_path": "Service heating appliances, keep vents and chimneys clear, install and test CO alarms and run generators outdoors away from windows.",
        "stop_line": "Stop: get everyone outside to fresh air, call emergency services and do not re-enter until responders say it is safe.",
    },
    "shelter-indoor-emergency": {
        "hazard": "Staying inside can expose you to carbon monoxide, smoke, rising water or structural damage, while leaving can expose you to the hazard outside.",
        "recognize": "Official evacuation orders, a CO alarm, smoke or gas smell, rising water, or walls, ceiling or ground shifting.",
        "safe_path": "Follow official guidance, keep a battery or hand-crank radio, close doors and vents only when officials say to, and keep a safe route clear.",
        "stop_line": "Stop and leave by a safe route or call emergency services when there is smoke, gas, a CO alarm, rising water or an evacuation order.",
    },
    "shelter-weatherproofing": {
        "hazard": "Draft sealing can trap carbon monoxide, block combustion air or create mold when a home becomes too tight and damp.",
        "recognize": "Staining or condensation, musty smell, backdraft at heaters, blocked vents or caulk over mold.",
        "safe_path": "Seal drafts with approved materials, keep vent openings clear, use bath and kitchen fans and fix leaks before air-sealing.",
        "stop_line": "Stop for gas appliance backdraft, blocked vents, mold over about 10 square feet or structural work; call a qualified professional.",
    },
    "survival-priorities": {
        "hazard": "Panic and rushing into traffic, water, fire or unstable ground turn one emergency into two.",
        "recognize": "Racing thoughts, moving fast, splitting from the group or ignoring a hazard just to reach phone signal.",
        "safe_path": "STOP, move away from immediate danger, check breathing and bleeding, keep the group together, then call for help.",
        "stop_line": "Stop and call emergency services for breathing trouble, severe bleeding, fire or any injury you cannot safely handle.",
    },
    "survival-signaling": {
        "hazard": "Climbing cliffs, wading into water or walking onto roads to signal can hurt you.",
        "recognize": "Uneven edges, traffic, fast water, slick rock or a signal spot you cannot reach safely.",
        "safe_path": "Signal from safe visible ground with a whistle, bright cloth, mirror or light in short repeated bursts.",
        "stop_line": "Stop and signal from a safe place; call emergency services for any rescue need and do not attempt a risky route.",
    },
    "survival-first-five-minutes": {
        "hazard": "Rushing from a safe spot into unknown terrain, or splitting up, causes falls, getting more lost and delays rescue.",
        "recognize": "Nobody knows the way, group members separate, someone is hurt, or you are near water, cliffs, roads or falling limbs.",
        "safe_path": "Stop, check danger and breathing, keep the group together, stay findable when safe and call or signal.",
        "stop_line": "Stop and call emergency services for any injury, danger or missing person; move only away from immediate danger.",
    },
    "survival-shelter-emergency": {
        "hazard": "Falling limbs, flash floods, cold ground and stoves in closed shelters can hurt or kill.",
        "recognize": "Leaning dead trees, gullies, damp ground, rising water, a glowing stove or a headache inside.",
        "safe_path": "Pick high level ground clear of hazards, make a low tarp shelter, add ground insulation and keep a vent open.",
        "stop_line": "Stop and call emergency services for exposure symptoms or carbon monoxide signs; never burn fuel inside a closed shelter.",
    },
    "survival-water-finding": {
        "hazard": "Unknown water can carry germs, and boiling does not remove fuel or chemicals.",
        "recognize": "Cloudy water, a fuel or chemical smell, nearby spills, dead animals or a source you cannot identify.",
        "safe_path": "Treat unknown water as unsafe, strain cloudy water through clean cloth, boil for 1 minute (3 minutes above 6,500 feet), and store it covered and labeled.",
        "stop_line": "Stop and find another source for fuel or chemical smells; follow local public-health advice for illness or unsafe water.",
    },
    "survival-fire-basics": {
        "hazard": "Fires spread through wind, embers, dry grass and unattended flames and cause burns.",
        "recognize": "Wind, dry grass, a burn ban, low branches, a fire near tents, flying embers or a warm ash bed.",
        "safe_path": "Check burn rules, clear a 10-foot area and keep 15 feet from tents and gear, keep water and a shovel ready and put the fire out cold.",
        "stop_line": "Stop and call emergency services if a fire spreads or cannot be put out; never leave a fire warm or unattended.",
    },
    "survival-clothing-layering": {
        "hazard": "Wet cotton, wind and cold ground pull heat from the body and can lead to hypothermia.",
        "recognize": "Shivering, wet clothes, numb fingers, confusion, stumbling, slurred speech or drowsiness.",
        "safe_path": "Wear a wicking base, insulating middle and weather shell, stay dry, add ground insulation and carry spare socks, hat and gloves.",
        "stop_line": "Stop and get the person out of the weather, into dry layers, and call emergency services for confusion, stumbling or drowsiness; do not give alcohol.",
    },
    "survival-tools-knife-safety": {
        "hazard": "Knives and hand tools cut when they slip, are dull, or have a loose handle or lock.",
        "recognize": "Cracked handle, loose lock, wobble, dull edge, an open blade in a pocket or cutting toward your hand.",
        "safe_path": "Inspect the tool, cut away from your body with steady force, close and sheath it for movement and follow local knife rules.",
        "stop_line": "Stop for a cracked handle, failed lock or deep cut; retire the tool and get medical help for any serious cut.",
    },
    "survival-exposure-protection": {
        "hazard": "Cold, heat, wind and wet can turn into hypothermia, heat illness or exhaustion.",
        "recognize": "Shivering, confusion, stumbling or sleepiness in cold; heavy sweating, weakness, headache or confusion in heat.",
        "safe_path": "Use layers, shade, water and rest, and plan around the hottest and coldest parts of the day.",
        "stop_line": "Stop and call emergency services for confusion, fainting, stopped sweating or heat stroke signs; cool or warm the person while help comes.",
    },
    "survival-navigation-route": {
        "hazard": "Low visibility, fast water and guesses can lead to falls, hypothermia or getting more lost.",
        "recognize": "No matching landmark, fog, fading light, an unmarked split, a fast stream or a phone with no signal and no paper map.",
        "safe_path": "Carry a paper map and compass, leave a route card, orient and follow bearings with landmarks and check distance.",
        "stop_line": "Stop and stay visible if you cannot confirm your position; call or signal for help and do not cross fast water or cliffs.",
    },
    "survival-weather-awareness": {
        "hazard": "Lightning, floods, wind and sudden storms can injure or kill even on a short walk.",
        "recognize": "Thunder, darkening sky, rising wind, heavy rain, forecast warnings and water covering roads.",
        "safe_path": "Check the forecast, set a turn-back time, shelter in a substantial building or hard-topped vehicle, wait 30 minutes after the last thunder and avoid flood water.",
        "stop_line": "Stop and get indoors or into a hard-topped vehicle for thunder; call emergency services for flooding, a lightning strike or injury.",
    },
    "survival-food-foraging-limits": {
        "hazard": "Wild plants and mushrooms can look like edible ones but be toxic, and food can spoil in warmth.",
        "recognize": "An unknown plant or mushroom, a phone-app match, roadside spraying, bulging cans or food left warm for hours.",
        "safe_path": "Use shelf-stable food you know, cook outdoors with a fuel stove, keep raw and cooked food apart and never eat wild food without a local expert's certain identification.",
        "stop_line": "Stop and call poison control or emergency services for any suspected poisoning; do not wait for symptoms.",
    },
    "survival-hygiene-sanitation": {
        "hazard": "Dirty hands, waste near water and moldy or contaminated items spread illness.",
        "recognize": "No soap, waste near streams or camp, cloudy water downstream, mold or items soaked in flood water.",
        "safe_path": "Use a toilet or dig a cathole 6 to 8 inches deep and 200 feet from water, camp and trails, wash hands at least 20 seconds and keep clean and dirty items apart.",
        "stop_line": "Stop and get medical help for fever, vomiting, diarrhea or dehydration; follow local rules where packing out waste is required.",
    },
    "survival-first-aid-response": {
        "hazard": "Rushing into an unsafe scene or trying advanced procedures beyond your training can hurt you or the patient.",
        "recognize": "Live wires, traffic, fire, deep water, heavy bleeding, trouble breathing or someone not responding normally.",
        "safe_path": "Check the scene is safe, call emergency services and follow the dispatcher, press firmly on bleeding with a barrier and keep the person calm and warm.",
        "stop_line": "Stop: this guide teaches recognition and stabilization only. Call emergency services for breathing trouble, heavy bleeding, head injury or confusion, and take a certified course.",
    },
    "survival-vehicle-breakdown": {
        "hazard": "Traffic, cold, carbon monoxide from a blocked exhaust and leaving the vehicle in snow can hurt or kill.",
        "recognize": "A vehicle near a lane, snow around the tailpipe, exhaust inside, shivering or confusion, and no safe building in sight.",
        "safe_path": "Pull off safely, use hazard lights, call for help, stay in the vehicle in bad weather and run the engine about 10 minutes per hour with a window cracked and the exhaust clear.",
        "stop_line": "Stop and call emergency services for carbon monoxide signs, injury or traffic danger; stay with the vehicle when it is safe.",
    },
    "survival-kits-and-checklists": {
        "hazard": "Expired food, wrong items or missing supplies can fail when you need them.",
        "recognize": "Swollen or dented cans, expired medicine, dead batteries, missing water or a kit not checked in a year.",
        "safe_path": "Store at least 1 gallon of water per person per day for several days, check food, lights, radio, medicines and first aid at least yearly and keep printed checklists.",
        "stop_line": "Stop and replace anything expired, damaged or unsafe; call local emergency services for real emergencies.",
    },
    "survival-vehicle-rv-safety": {
        "hazard": "Carbon monoxide from fuel burning in a closed RV and propane leaks can cause sudden death.",
        "recognize": "A CO alarm, headache, dizziness, nausea, confusion, a rotten-egg propane smell or hissing.",
        "safe_path": "Keep combustion outside the RV, keep vents clear, install and test a CO alarm, and keep propane appliances and cylinders upright and maintained.",
        "stop_line": "Stop: for a CO alarm, get everyone outside to fresh air and call emergency services; for a propane smell, avoid flames, sparks, switches and phones, get everyone out and call the supplier or your local emergency number (911 in the U.S.) from a safe distance.",
    },
    "survival-group-drill": {
        "hazard": "A drill that runs in the dark, uses real hazards or lacks a supervisor can turn practice into a real emergency.",
        "recognize": "Real fire, smoke, traffic, deep water, damaged batteries or chemicals, or a group with no stop signal and no supervisor.",
        "safe_path": "Run short daylight drills in a known area with supervision, a phone with signal, a stated stop signal and safe props, then debrief and fix one gap.",
        "stop_line": "Stop the drill at once for real danger or injury and call emergency services; resume only when it is safe.",
    },
    "survival-study-capstone": {
        "hazard": "A drill that uses real hazards or runs unsupervised can turn practice into a real emergency.",
        "recognize": "Real smoke, flame, damaged batteries, chemicals, traffic, deep water, or no supervisor and no stop signal.",
        "safe_path": "Run short daytime drills in a known place with supervision, a phone with signal, a stop signal and safe props only.",
        "stop_line": "Stop the drill at once for real danger or injury and call emergency services.",
    },
})

# Aliases so ``learning_curriculum`` can collect this module like the other batches.
EXTRA_TOPICS = RECYCLING_TOPICS
EXTRA_LESSONS = RECYCLING_LESSONS
EXTRA_FIELD_TASKS = RECYCLING_FIELD_TASKS
EXTRA_CURRICULUM = RECYCLING_CURRICULUM

# Extra card-to-topic links for existing topics are built from CURRICULUM source_ids.
SOURCE_TOPIC_ADDITIONS: Dict[str, List[str]] = {}
