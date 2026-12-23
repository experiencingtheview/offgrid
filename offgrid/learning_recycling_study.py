"""Scavenging, recycling and repair study guides, level self-tests and hazards.

Every Scavenging and Repair topic gets one complete study guide in the same
format as Survival: objectives, a plain-language overview, defined key terms,
active-recall questions with answers, a reuse/recycle/walk-away scenario, common
mistakes, a one-page checklist, a hands-on drill, spaced-review prompts, a
payoff, a four-part safety explanation and provenance that points to the
verified source cards.

The guide is self-contained and offline.  No threshold is invented: each hazard
points to a government, extension, industry or standards source card, and where
sources differ the safer option is taught.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Sequence

from . import learning_recycling_data as _data


def _qa(pairs: Sequence[Any]) -> List[Dict[str, str]]:
    return [{"question": str(q), "answer": str(a)} for q, a in pairs]


def _terms(pairs: Sequence[Any]) -> List[Dict[str, str]]:
    return [{"term": str(t), "definition": str(d)} for t, d in pairs]


def _g(
    level: int,
    overview: Sequence[str],
    terms: Sequence[Any],
    recall: Sequence[Any],
    scenario: Sequence[str],
    mistakes: Sequence[str],
    checklist: Sequence[str],
) -> Dict[str, Any]:
    return {
        "level": int(level),
        "overview": [str(item) for item in overview],
        "key_terms": _terms(terms),
        "recall": _qa(recall),
        "scenario": {
            "prompt": str(scenario[0]),
            "answer": str(scenario[1]),
            "explanation": str(scenario[2]),
        },
        "common_mistakes": [str(item) for item in mistakes],
        "summary_checklist": [str(item) for item in checklist],
    }


STUDY_GUIDES: Dict[str, Dict[str, Any]] = {}

# ---------------------------------------------------------------------------
# Scavenging Level 0
# ---------------------------------------------------------------------------
STUDY_GUIDES["scavenging-safe-salvage"] = _g(
    0,
    [
        "Safe salvage starts with permission and a distance look. You want useful material, not an injury or a mess. Ask the owner before taking anything, wear gloves and eye protection, and check the pile for sharp edges, heavy items and hazards before you reach in.",
        "Some items are not salvage at all. Unknown liquids, swollen batteries, pressurized tanks, leaking containers and needles are walk-away items. Keep others away and call local authorities or household hazardous waste.",
    ],
    [
        ("salvage", "Useful material or parts recovered from waste. Check condition and safety before reuse."),
        ("personal protective equipment (PPE)", "Gloves, eye protection and other gear worn to lower a specific risk."),
        ("household hazardous waste", "Leftover household products that can harm people or the environment and need a special collection point."),
    ],
    [
        ("What is the first step before taking anything from a salvage pile?", "Ask the owner for permission."),
        ("Which three walk-away items should you never pick up?", "Unknown liquid containers, swollen or damaged batteries, and dented or leaking pressurized tanks. Needles and chemical powders are also walk-away items."),
        ("What protective gear helps with a general clean-out?", "Gloves and eye protection, plus a dust mask when dust is likely."),
        ("What should you do if you find an unlabeled container?", "Do not open, smell or carry it. Keep others away and call local authorities or household hazardous waste."),
    ],
    (
        "You find a jar with amber liquid and no label, a box of clean jars and a rusty propane canister in a shed. Reuse, recycle, or walk away, and why?",
        "Take only the clean jars after checking them; leave the unknown liquid and the rusty canister alone and tell the owner they need household hazardous waste or the supplier. Walk away from both hazards.",
        "Clean jars are safe salvage. Unknown liquid and a damaged cylinder are walk-away items that need a proper collection route.",
    ),
    [
        "Opening or smelling an unknown container to find out what it is.",
        "Carrying a leaking container or loose battery in the car.",
        "Skipping gloves and eye protection in a mixed pile.",
    ],
    [
        "Ask permission first.",
        "Look before touching; gloves and eye protection on.",
        "Leave unknown liquids, damaged batteries, tanks and needles alone.",
        "Keep others away and call household hazardous waste for hazards.",
        "Wash hands after sorting and before eating.",
    ],
)

STUDY_GUIDES["scavenging-identify-materials"] = _g(
    0,
    [
        "Most useful salvage is metal, wood, glass, hard plastic or fabric. Knowing what an item is made of tells you if it can be washed, tested, reused or must be left alone. Look at the label and the surface before you touch.",
        "Hard, non-porous materials such as metal, glass and solid wood are the easiest to clean and reuse. Unknown liquids, powders, leaking containers, swollen batteries and tanks are walk-away items. Wear gloves and wash hands after sorting.",
    ],
    [
        ("salvage", "Useful material or parts recovered from waste. Check condition and safety before reuse."),
        ("contamination", "Harmful germs, chemicals or dirt in or on an item. Clean and check it before reuse."),
        ("sorting", "Grouping recovered items by material, condition and safe use."),
    ],
    [
        ("Which materials are usually easy to clean and reuse?", "Metal, glass, solid wood and hard plastic."),
        ("What do you do with an unlabeled jug that has liquid in it?", "Leave it alone. Do not open, smell or carry it; call household hazardous waste or local authorities."),
        ("Why wear gloves when sorting dirty salvage?", "Gloves protect against sharp edges, dirt and germs."),
        ("What should you do with your hands after handling dirty salvage?", "Wash them with soap and water before you eat or touch your face."),
    ],
    (
        "You find a wooden stool, a bag of fabric, a plastic crate, an unlabeled jug with liquid and a puffy battery on a curb. Reuse, recycle, or walk away, and why?",
        "Leave the jug and the puffy battery alone and call household hazardous waste for them; pick up the stool, fabric and crate only after checking for damage, wearing gloves. So you walk away from the two hazards.",
        "The jug and battery are walk-away items because they may hold chemicals or catch fire. The stool, fabric and crate are ordinary materials you can clean and reuse.",
    ),
    [
        "Trying to identify a liquid by its smell.",
        "Assuming a hard plastic item is clean because it looks nice.",
        "Mixing hazardous finds in with clean salvage.",
    ],
    [
        "Look from a distance for labels and damage.",
        "Wear gloves before touching dirty items.",
        "Sort by material: metal, wood, glass, hard plastic, fabric.",
        "Leave unknown liquids and powders alone.",
        "Wash hands when done.",
    ],
)

STUDY_GUIDES["recycling-reduce-reuse-recycle"] = _g(
    0,
    [
        "EPA's waste hierarchy puts reduce and reuse first, then recycling and composting, then disposal. The best item is the one you never had to throw away; next best is reusing or donating what still works.",
        "Recycling only works when items match local rules. Keep recyclables clean and dry, place them loose, and keep plastic bags, cords, food, liquids, batteries and chemicals out. EPA advises: when in doubt, throw it out, because wishful recycling can spoil a whole load.",
    ],
    [
        ("waste hierarchy", "EPA's order of waste choices: reduce and reuse first, then recycle and compost, then disposal."),
        ("wishcycling", "Putting an item in the recycling bin in the hope it will be recycled even though the local program may not accept it."),
        ("tangler", "A long or stretchy item such as a plastic bag, cord or string of lights that wraps around recycling sorting gears."),
    ],
    [
        ("What is first in the waste hierarchy?", "Reduce and reuse. Recycling and composting come next, and disposal is last."),
        ("How should recyclables go in the bin?", "Clean, dry and loose, not inside a bag."),
        ("What are three things that must stay out of the recycling bin?", "Food and liquids, plastic bags and cords, and batteries or chemicals."),
        ("What does 'when in doubt, throw it out' mean?", "If you are not sure your local program accepts an item, put it in the trash so it does not spoil the recycling load."),
    ],
    (
        "You find a greasy pizza box, a dead AA battery and a clean plastic bottle. Reuse, recycle, or walk away from each, and why?",
        "Recycle the clean bottle, put the greasy box bottom in the trash (recycle the clean top if local rules allow), and take the battery to a battery drop-off. Reuse, recycle, or walk away from the wrong bins.",
        "Food and grease spoil paper recycling, the clean bottle is accepted where local rules say so, and batteries never belong in trash or recycling because they can start fires.",
    ),
    [
        "Putting items in the recycling bin to feel helpful and hoping for the best.",
        "Leaving food or liquid in containers.",
        "Bundling recyclables in a plastic bag.",
    ],
    [
        "Reduce and reuse before recycling.",
        "Check your local accepted list.",
        "Rinse and dry recyclables and place them loose.",
        "Keep plastic bags, cords, food, batteries and chemicals out.",
        "When in doubt, throw it out.",
    ],
)

# ---------------------------------------------------------------------------
# Scavenging Level 1
# ---------------------------------------------------------------------------
STUDY_GUIDES["scavenging-clean-decontaminate"] = _g(
    1,
    [
        "Cleaning removes dirt, germs and mold from a salvaged item so it is safe to handle and reuse. For hard, non-porous items, scrub with detergent and water, rinse and dry completely. EPA says the key to mold control is fixing moisture, and the key to cleanup is drying fully.",
        "Protect yourself: gloves, eye protection and an N95 respirator for mold or dust, in fresh air. Do not paint over mold and never mix cleaners. Bleach and ammonia make toxic gas. Porous items that are moldy or stayed wet, such as cushions, carpet and mattresses, usually need to be discarded.",
    ],
    [
        ("decontamination", "Removing dirt, germs, mold or chemicals from an item or surface so it is safe to handle or reuse."),
        ("mold", "Fungi that grow on damp materials. Clean small areas on hard surfaces with detergent and water, dry fully, and discard porous moldy items."),
        ("personal protective equipment (PPE)", "Gloves, eye protection, an N95 respirator and other gear worn to lower a specific risk."),
    ],
    [
        ("How do you clean mold from a hard surface?", "Scrub it with detergent and water, then dry it completely."),
        ("What do you do with a moldy cushion or carpet?", "Discard it. Porous items can hold mold where cleaning cannot reach."),
        ("What PPE helps for mold cleanup?", "Gloves, eye protection and at least an N95 respirator, plus fresh air."),
        ("What is the rule about mixing cleaners?", "Never mix cleaners. Bleach with ammonia or other cleaners makes toxic vapors."),
    ],
    (
        "You find a sturdy plastic crate with light surface mold and a soggy upholstered stool cushion. Reuse, recycle, or walk away, and why?",
        "Clean the crate with detergent and water and dry it fully, wearing gloves, eye protection and an N95 in fresh air; discard the moldy cushion because it is porous. Reuse the crate and walk away from the cushion.",
        "Hard plastic can be scrubbed and dried. The porous cushion can hold mold, so discard it.",
    ),
    [
        "Painting or sealing over mold without cleaning it.",
        "Mixing bleach and ammonia to make a stronger cleaner.",
        "Keeping a moldy mattress, carpet or foam cushion.",
    ],
    [
        "Fix the moisture problem first.",
        "Wear gloves, eye protection and an N95 respirator.",
        "Work in fresh air and never mix cleaners.",
        "Scrub hard surfaces with detergent and water and dry fully.",
        "Discard porous moldy items and get help for large or hidden mold.",
    ],
)

STUDY_GUIDES["scavenging-test-before-reuse"] = _g(
    1,
    [
        "A quick check before reuse catches damage before it hurts someone. Unplug the item first, then inspect the plug, strain relief, full cord, casing, switch and lock. CPSC and OSHA say damaged cords and plugs must be replaced, not taped, and hot plugs or sockets are warning signs.",
        "For a meter or low-voltage item, check the meter on a known good source first, because a bad fuse or lead can give a false reading. Anything mains-powered, opened or heating-related is a stop line: retire it or use a qualified electrician.",
    ],
    [
        ("short circuit", "An unintended low-resistance path that lets too much current flow and can cause heat or fire."),
        ("low-voltage", "A small-voltage circuit such as a battery or USB project. It still needs correct wiring and checks."),
        ("multimeter", "A meter that measures voltage, current or resistance. Check it on a known source and pick the right range."),
    ],
    [
        ("What are four damage signs that take a reused item out of service?", "A cracked or cut cord, exposed wire, tape repairs, bent or missing plug pins, a hot plug, a cracked casing or a loose switch."),
        ("What do you do with a damaged cord?", "Replace it with the correct part or retire the item. Never tape or trim it."),
        ("How do you check a meter before trusting it?", "Test it on a known good low-voltage source first."),
        ("What should you do before inspecting any electrical item?", "Unplug it by pulling the plug, not the cord."),
    ],
    (
        "You find a working desk lamp with a taped crack in its cord and a small portable fan with a bent plug pin. Reuse, recycle, repair, or walk away, and why?",
        "Walk away from the taped lamp as-is: replace the cord with the maker part or retire it. Do not bend or force the fan plug: replace the plug or retire the fan.",
        "Tape is not a repair, and bent pins create poor connections and heat. Both items need a proper replacement part or retirement.",
    ),
    [
        "Using electrical tape on a cut or cracked cord.",
        "Forcing a bent or three-prong plug to fit.",
        "Testing a mains circuit with a meter just because you checked the battery range.",
    ],
    [
        "Unplug before inspecting.",
        "Check the plug, cord, casing, switch and lock.",
        "Replace damaged parts with the correct part or retire the item.",
        "Check a meter on a known source before trusting it.",
        "Leave mains and opened cases to a qualified electrician.",
    ],
)

STUDY_GUIDES["scavenging-sort-and-store"] = _g(
    1,
    [
        "Good storage keeps salvage dry, labeled and ready to use. Sort by material into labeled bins on a shelf or pallet off the floor. Keep it away from food, children and pets, and away from damp that causes rust and mold.",
        "Hazards need their own containers. Keep fuel, chemicals and pressurized containers in labeled original packaging with secondary containment. Store batteries apart from metal and from other batteries; damaged batteries go in non-flammable material such as a plastic container with sand or cat litter, never in a metal tin.",
    ],
    [
        ("secondary containment", "A tray, tub or sealed container that holds a leak if the main container fails."),
        ("household hazardous waste", "Leftover household products that can harm people or the environment and need a special collection point."),
        ("sorting", "Grouping recovered items by material, condition and safe use."),
    ],
    [
        ("How should a spent or damaged lithium battery be stored until collection?", "Taped or bagged, apart from other batteries and metal, in non-flammable material such as a plastic container with sand or cat litter."),
        ("Where do fuel and chemicals belong?", "In their labeled original containers, closed and upright, in secondary containment, out of reach of children and pets and away from food."),
        ("Why keep salvage off the floor and dry?", "Damp causes rust, mold and weak parts; labeled bins off the floor keep items usable and safe."),
        ("What do you never do with a chemical container?", "Never reuse it for food or water."),
    ],
    (
        "On a shelf you find a clear jar that smells of paint thinner, a loose lithium battery and a box of clean screws. Reuse, recycle, or walk away, and why?",
        "Keep the jar sealed for household hazardous waste and never reuse it for food; put the battery in non-flammable storage for a battery drop-off; keep the clean screws in a labeled bin. Walk away from reusing the jar.",
        "Chemical glass cannot be cleaned for food, loose batteries are a short-circuit risk, and clean labeled hardware is fine to store.",
    ),
    [
        "Storing fuel, paint and weed killer on an open shelf with food.",
        "Keeping a damaged battery loose in a metal tin of other batteries.",
        "Reusing a chemical or fuel container for food or water.",
    ],
    [
        "Use dry, labeled bins off the floor.",
        "Keep batteries in non-flammable material apart from metal and other batteries.",
        "Keep chemicals and fuel in original labels and secondary containment.",
        "Keep all salvage away from food, children and pets.",
        "Post local collection contacts beside the shelf.",
    ],
)

STUDY_GUIDES["scavenging-hazard-walkaway"] = _g(
    1,
    [
        "Some salvage can hurt you before it looks dangerous. Learn the nine hazards: lithium batteries, capacitors, refrigerants, lead paint, asbestos, fuel and chemical containers, pressurized tanks, mold and e-waste. For each one you need the hazard, how to recognize it, the safe path if one exists, and the stop line.",
        "Your default is to stop at a distance and keep others away. Then use the path that matches the item: battery drop-off, household hazardous waste, certified electronics recycler, retailer take-back, or a certified or licensed professional. Never open, puncture, burn, smell or carry a leaking or unknown item.",
    ],
    [
        ("household hazardous waste", "Leftover household products that can harm people or the environment and need a special collection point."),
        ("lithium-ion battery", "A rechargeable battery that can catch fire if crushed, shorted or damaged. Never trash it; tape terminals and use a collection point."),
        ("asbestos", "A mineral fiber in old insulation, pipe wrap, ceiling texture and tiles. You cannot tell by looking; leave it intact and call a trained professional."),
        ("mold", "Fungi that grow on damp materials. Small hard-surface mold can be cleaned; porous moldy items are discarded and large mold needs a professional."),
    ],
    [
        ("Which five walk-away hazards are common in salvage?", "Lithium batteries, capacitors, refrigerants, lead paint, asbestos, fuel and chemical containers, pressurized tanks, mold and e-waste are the nine. Any five are correct."),
        ("What are the warning signs on a damaged lithium battery?", "Swelling, a cracked or torn case, dents, leaks, hissing, unusual heat or a burnt smell."),
        ("Why must you never open a microwave or fridge for parts?", "A microwave can hold a dangerous capacitor charge after unplugging, and a fridge holds refrigerant that must be recovered by a qualified technician."),
        ("Why can't you tell asbestos or lead paint by looking?", "Both are invisible hazards in ordinary-looking materials. Only a certified inspector and lab test can confirm lead paint or asbestos; assume they are present in old materials until tested."),
    ],
    (
        "In an old garage you find a puffy phone battery, a dented propane canister, a box of crumbling pipe wrap and a clean wooden crate. Reuse, recycle, or walk away, and why?",
        "Reuse the clean crate after checking it. Walk away from the puffy battery, the dented canister and the crumbling pipe wrap: they are fire, explosion and asbestos risks. Route the battery and canister to household hazardous waste and call an asbestos professional.",
        "Only clean wood is safe beginner salvage. The other three items are stop-line hazards that need special collection or trained professionals.",
    ),
    [
        "Handling a swollen battery or leaking container to 'save' it.",
        "Cutting refrigerant lines or opening sealed appliances for copper.",
        "Sweeping or bagging crumbling insulation or pipe wrap yourself.",
    ],
    [
        "Stop at a distance and keep others away.",
        "Name the hazard and look for the recognize signs.",
        "Use only the safe path for that hazard and your level.",
        "Leave leaking or unknown items untouched, keep others away and call local authorities or a professional.",
        "Call household hazardous waste, the supplier or emergency services for stop-line items.",
    ],
)

STUDY_GUIDES["repair-cords-and-casings"] = _g(
    1,
    [
        "Cords and plugs carry current to lamps, chargers and appliances. A damaged cord, plug or casing can expose live wires, overheat or start a fire. Unplug the item by pulling the plug, then inspect the plug, strain relief, full cord, casing and switch.",
        "CPSC says replace damaged cords, do not tape them and do not run cords under rugs or doorways. USFA says replace an appliance with a cracked, damaged or loose cord and never force a three-prong plug into a two-slot outlet. Fixed wiring and heating-appliance repairs belong to a qualified electrician.",
    ],
    [
        ("short circuit", "An unintended low-resistance path that lets too much current flow and can cause heat or fire."),
        ("fire extinguisher", "A tested device for small fires only, used when you know how and have a clear exit."),
        ("personal protective equipment (PPE)", "Gloves, eye protection or other gear worn to lower a specific risk."),
    ],
    [
        ("Why is tape a bad repair for a damaged cord?", "Tape does not restore insulation or strength. Deep cuts, exposed wires or a cord that bends at the damage need replacement."),
        ("What does a warm plug or outlet tell you?", "It may mean a poor connection or an overloaded cord, which can start a fire. Unplug it and stop using the cord or outlet."),
        ("What do you do with a cord that has a missing ground pin?", "Replace the plug or cord with the correct grounded part or retire the item. Never cut off or bypass the pin."),
        ("When do you call a qualified electrician?", "For fixed wiring, breaker panels, wall outlets and damaged heating appliances, or any repair beyond a simple approved cord replacement."),
    ],
    (
        "A second-hand space heater has a split cord jacket and a loose casing screw. Do you reuse, repair or walk away?",
        "Walk away from using it as-is. It needs the exact maker replacement cord and a secure casing, fitted by a qualified person, or retirement. A damaged heater cord is a fire stop line.",
        "Heaters draw high current and run hot. A split jacket and loose casing are serious fire and shock risks, so the safe path is maker parts with qualified help.",
    ),
    [
        "Taping a cut cord or forcing a three-prong plug into a two-slot outlet.",
        "Running cords under rugs, through doorways or under furniture.",
        "Opening a heater or mains appliance while it is plugged in.",
    ],
    [
        "Unplug by the plug before inspecting.",
        "Check the plug, strain relief, full cord, casing and switch.",
        "Replace damaged cords and plugs with the correct part or retire the item.",
        "Keep cords out from under rugs and doorways; use outdoor cords outdoors.",
        "Call a qualified electrician for fixed wiring and heating appliances.",
    ],
)

# ---------------------------------------------------------------------------
# Scavenging Level 2
# ---------------------------------------------------------------------------
STUDY_GUIDES["scavenging-hazard-batteries"] = _g(
    2,
    [
        "Lithium-ion batteries power phones, laptops, tools and electric vehicles. They can overheat and catch fire when crushed, shorted, damaged or overcharged. EPA says they must never go in household trash or recycling bins, because fires start in trucks and at recycling plants.",
        "For everyday batteries, tape the terminals with non-conductive tape or bag each one separately, then take them to a battery drop-off or household hazardous waste site. For a damaged or swollen battery, do not charge or press it; keep it away from flammables in non-flammable material such as a plastic container with sand or cat litter, and call household hazardous waste. Never open a battery pack.",
    ],
    [
        ("lithium-ion battery", "A rechargeable battery that can catch fire if crushed, shorted or damaged. Never trash it; tape terminals and use a collection point."),
        ("household hazardous waste", "Leftover household products that can harm people or the environment and need a special collection point."),
        ("secondary containment", "A tray, tub or sealed container that holds a leak or fire risk inside if the main container fails."),
    ],
    [
        ("What are the warning signs of a damaged lithium-ion battery?", "Swelling or puffiness, a cracked or torn case, dents, leaks, hissing, unusual heat or a burnt smell."),
        ("How do you prepare a spent battery for collection?", "Tape the terminals with non-conductive tape or place each battery in its own plastic bag."),
        ("What do you do with a swollen battery?", "Do not charge, press or carry it loose. Keep it away from flammables in non-flammable storage and call household hazardous waste."),
        ("Why should you never open a battery pack?", "Damaged or shorted cells can catch fire. Recycle the pack intact at a battery or electronics drop-off."),
    ],
    (
        "You find a cracked power-tool battery on the curb that is warm to the touch and faintly hissing. Reuse, recycle, or walk away, and why?",
        "Walk away and keep others away: heat and hissing mean a damaged lithium pack that can catch fire. Call local household hazardous waste or emergency services for collection; never carry it loose or trash it.",
        "A warm, hissing, cracked battery is a fire risk. Leave it and call for expert handling.",
    ),
    [
        "Putting batteries in the trash or recycling bin out of convenience.",
        "Charging a swollen battery to see if it recovers.",
        "Storing damaged batteries loose with metal or good batteries.",
    ],
    [
        "Keep batteries out of trash and recycling.",
        "Tape terminals or bag each battery separately.",
        "Inspect for swelling, cracks, leaks or heat.",
        "Store damaged batteries apart in non-flammable material until collection.",
        "Keep a damaged battery away from flammables in non-flammable storage and call household hazardous waste for a fire risk; do not open, cut, crush or charge it.",
    ],
)

STUDY_GUIDES["scavenging-hazard-capacitors-refrigerants"] = _g(
    2,
    [
        "Some appliances hold hazards inside even when unplugged. Capacitors in microwaves, power supplies and air conditioners can keep a dangerous electric charge after the power is off; OSHA says stored energy must be discharged and treated as energized. Refrigerants in fridges, freezers and air conditioners are under pressure and must be recovered, not released.",
        "For a beginner the safe path is simple: keep sealed units whole and closed. Unplug on the outside only, then use retailer take-back, municipal bulky pickup, certified scrap collection or a qualified technician. Never open panels, touch circuit boards, discharge a capacitor, cut refrigerant lines or puncture them; EPA Section 608 prohibits knowingly venting refrigerant.",
    ],
    [
        ("capacitor", "A part that stores electric energy. A capacitor can hold a dangerous charge after power is removed, so treat sealed units as energized and do not open them."),
        ("refrigerant", "The gas or liquid in fridges, freezers and air conditioners that moves heat. It must be recovered by proper equipment; do not cut lines or let it escape."),
        ("household hazardous waste", "Leftover household products that can harm people or the environment and need a special collection point."),
    ],
    [
        ("Why can a microwave shock you after it is unplugged?", "A high-voltage capacitor can hold a dangerous charge after the power is removed."),
        ("Why is venting refrigerant not allowed?", "EPA Section 608 prohibits knowingly venting refrigerants during service, repair or disposal because they harm the ozone layer or climate."),
        ("What is the safe route for an old fridge or air conditioner?", "Retailer take-back, municipal bulky pickup, certified scrap collection or a qualified technician who recovers the refrigerant."),
        ("What do you do with a microwave you no longer want?", "Keep it whole and take it to an electronic or scrap collection that handles capacitors properly, or a qualified repair technician."),
    ],
    (
        "A friend offers you an old microwave and a window air conditioner for a scrap project. You want the copper inside. Reuse, recycle, or walk away from taking them apart, and why?",
        "Walk away from taking them apart yourself: the microwave can hold a lethal capacitor charge and the air conditioner holds refrigerant that must be recovered. Send both whole to a proper scrap or e-waste collection, or a qualified technician.",
        "Both sealed units carry hazards that beginners cannot make safe. Keep them whole and use the professional route.",
    ),
    [
        "Opening a microwave or power supply to remove parts.",
        "Cutting or puncturing refrigerant lines for copper.",
        "Putting an old fridge or air conditioner in the household recycling bin.",
    ],
    [
        "Treat capacitors as energized even after unplugging.",
        "Keep sealed units closed and leave circuit boards untouched; use a qualified technician or retailer take-back.",
        "Keep refrigerant lines sealed and intact; use retailer take-back, municipal bulky pickup or a qualified technician.",
        "Keep appliances whole for take-back, municipal pickup or a qualified technician.",
        "Call a qualified technician or proper collection program for disposal.",
    ],
)

STUDY_GUIDES["scavenging-hazard-building-materials"] = _g(
    2,
    [
        "Old buildings hide two invisible hazards: lead paint in homes built before 1978, and asbestos in insulation, pipe wrap, ceiling texture, floor tiles and shingles. Sanding, scraping, sweeping, cutting or breaking these materials releases lead dust or tiny asbestos fibers that can cause lasting harm.",
        "You cannot tell either one by looking. Assume lead paint in pre-1978 homes and treat crumbling old materials as possible asbestos until a certified inspector tests them. Leave suspect material intact, wipe painted dust with damp cloths, and hire a certified lead-safe renovator or trained asbestos professional for renovation, sampling or removal.",
    ],
    [
        ("lead-based paint", "Paint containing lead, common in homes built before 1978. Sanding or scraping makes harmful dust; assume lead until a certified inspector tests it."),
        ("asbestos", "A mineral fiber in old insulation, pipe wrap, ceiling texture and tiles. Leave it intact and call a trained professional."),
        ("mold", "Fungi that grow on damp materials. Fix moisture, clean small hard-surface areas and discard porous moldy items."),
    ],
    [
        ("Which homes may have lead-based paint, and how do you know for sure?", "Homes built before 1978 may have it, and the older the home the more likely. Only a certified inspector and lab test can confirm it."),
        ("Which four old materials may contain asbestos?", "Pipe wrap, boiler or attic insulation, textured ceilings and walls, vinyl floor tiles and backing, roofing and siding shingles, and heat boards around stoves."),
        ("What do you never do to suspect asbestos material?", "Never dust, sweep, vacuum with an ordinary vacuum, saw, sand, scrape, cut or break it."),
        ("How do you safely clean light paint dust from old windowsills in a pre-1978 home?", "Wipe with a damp cloth or paper towel and wet mop floors. Do not dry sweep or use a vacuum with beater bars."),
    ],
    (
        "You find a box of crumbling pipe wrap and a stack of chipped old window trim from a 1958 house. Reuse, recycle, or walk away, and why?",
        "Walk away from both: crumbling pipe wrap may be asbestos and chipped trim from a pre-1978 house may be lead paint. Do not move, sand or break them; call a certified asbestos professional and a certified lead inspector or renovator.",
        "Both items are stop-line hazards that need testing and certified handling. Reusing or recycling them yourself would spread fibers or lead dust.",
    ),
    [
        "Sanding or dry scraping old painted trim.",
        "Sweeping up or shop-vacuuming crumbling insulation or pipe wrap.",
        "Assuming old paint or insulation is safe because it looks ordinary.",
    ],
    [
        "Assume lead paint in pre-1978 homes and test with a certified inspector.",
        "Treat crumbling old materials as possible asbestos.",
        "Leave suspect materials intact and call a trained asbestos or lead professional; do not sand, scrape, sweep, vacuum, cut or break them.",
        "Clean paint dust with damp cloths only.",
        "Hire certified lead-safe or asbestos professionals for renovation, sampling or removal.",
    ],
)

STUDY_GUIDES["scavenging-hazard-chemicals-tanks-mold"] = _g(
    2,
    [
        "Fuel, solvents, cleaners, pesticides and unknown liquids can catch fire, give off toxic fumes, burn skin or poison someone. Pressurized cylinders and aerosol cans can leak or explode when damaged or heated. Mold on damp porous items can trigger allergies and lung problems.",
        "Read labels for words like danger, poison, flammable, corrosive or toxic, keep products closed in their original containers, never mix cleaners and never reuse a chemical or fuel container for food or water. Take leftovers and damaged cylinders to household hazardous waste or the supplier. For mold, clean small hard areas with detergent and water and PPE; discard moldy porous items and call a professional for large or hidden mold.",
    ],
    [
        ("household hazardous waste", "Leftover household products that can harm people or the environment and need a special collection point."),
        ("pressurized cylinder", "A tank that holds gas under pressure. Never puncture, incinerate or trash it; damaged cylinders go to a supplier or household hazardous waste."),
        ("mold", "Fungi that grow on damp materials. Small hard-surface mold can be cleaned; porous moldy items are discarded and large mold needs a professional."),
        ("ventilation", "Fresh air movement that removes fumes and moisture. Open windows or work outside with chemicals and mold."),
    ],
    [
        ("What label words mean a product needs household hazardous waste disposal?", "Caution, warning, danger, poison, flammable, reactive, corrosive or toxic."),
        ("What are the rules for a damaged, rusty or fire-damaged propane cylinder?", "Never use it, never refill it, never puncture or trash it. Keep it upright and take it to a supplier or household hazardous waste site."),
        ("When can you clean mold yourself, and when do you get help?", "EPA says a small area, less than about 10 square feet, can usually be cleaned yourself with PPE, detergent and water. Larger areas, lots of water damage or hidden mold need an experienced professional."),
        ("What is the rule about mixing cleaning products?", "Never mix them. Bleach with ammonia or other cleaners makes toxic gas."),
    ],
    (
        "You find a rusty propane canister, a bulging unlabeled jug and a moldy carpet roll in a garage. Reuse, recycle, or walk away, and why?",
        "Walk away from all three. The canister is a pressure hazard, the unlabeled jug may hold a dangerous chemical, and the moldy carpet is a porous mold risk. Call household hazardous waste or the propane retailer and discard the carpet as local rules allow.",
        "None of these are safe beginner projects. Each has its own safe disposal route; never open, empty, burn or reuse them.",
    ),
    [
        "Pouring unknown liquid down a drain or into the ground.",
        "Refilling or trashing a rusty or damaged cylinder.",
        "Cleaning a moldy mattress, carpet or foam cushion to reuse it.",
    ],
    [
        "Read labels and never open, smell or mix unknown products.",
        "Use only clean food-grade containers for food and water; recycle chemical and fuel containers at household hazardous waste.",
        "Use supplier take-back or household hazardous waste for cylinders; never refill, puncture, burn or trash them.",
        "Clean only small mold areas with gloves, eye protection, an N95 respirator and fresh air.",
        "Discard porous moldy items and hire a professional for large or hidden mold.",
    ],
)

STUDY_GUIDES["scavenging-hazard-e-waste"] = _g(
    2,
    [
        "Electronics contain valuable metals and plastics, plus hazards. Old CRT televisions and monitors have lead in the funnel glass, devices hold lithium batteries and capacitors, and personal data hides on drives. EPA encourages reuse and repair first, then certified recycling.",
        "Before donating or recycling, back up and delete personal data and remove batteries where the maker says they come out. Keep screens, CRTs and battery cases whole; never break, crush or burn them. Use a certified electronics recycler (R2 or e-Stewards), a retailer take-back or a local e-waste collection.",
    ],
    [
        ("e-waste", "Used electronics such as phones, computers, TVs and monitors. Reuse or repair working items, delete data, remove batteries and use a certified recycler."),
        ("cathode ray tube (CRT)", "The leaded glass screen in older TVs and monitors. Keep it whole and send it to a certified electronics recycler."),
        ("certified electronics recycler", "An electronics recycler audited by an independent program such as R2 or e-Stewards for safe handling, data security and environmental practice."),
    ],
    [
        ("What hazard is in old CRT televisions and monitors?", "Lead in the funnel glass. Keep them whole and use a certified electronics recycler."),
        ("What should you do before donating or recycling a device?", "Back up and delete personal data, and remove batteries where the maker says they come out."),
        ("What makes an electronics recycler certified?", "It is audited by an independent third-party program such as R2 or e-Stewards for safe recycling, data destruction and environmental practice."),
        ("What do you do with a device that has a swollen battery?", "Do not press, charge or pry it. Keep the device dry and take it whole to a certified electronics recycler or battery drop-off."),
    ],
    (
        "You find a box with a working tablet, a cracked CRT monitor and a laptop with a swollen battery. Reuse, recycle, or walk away, and why?",
        "Reuse the working tablet after wiping your data, or donate it. Recycle the CRT whole through a certified electronics recycler. Walk away from opening the laptop yourself: keep it whole and take it to a certified recycler or battery drop-off because the swollen battery is a fire risk.",
        "Working electronics should be reused first. CRTs contain lead and a swollen battery can catch fire, so both need a certified route and must stay whole.",
    ),
    [
        "Breaking a CRT or smashing a screen to fit it in a bag.",
        "Trashing working electronics without wiping personal data.",
        "Prying out a swollen battery yourself.",
    ],
    [
        "Reuse or repair working devices first.",
        "Back up and delete personal data before disposal.",
        "Remove batteries only where the maker says they come out.",
        "Keep screens, CRTs and batteries whole; never break or burn them.",
        "Use a certified recycler (R2 or e-Stewards) or local e-waste collection.",
    ],
)

STUDY_GUIDES["scavenging-reuse-pathways"] = _g(
    2,
    [
        "The safest reuse keeps an item doing the same job. A clean glass jar that held pickles can hold dry food; a sturdy shelf stays a shelf. Repair comes next when a safe, simple fix exists, and upcycling is a new job only when the material fits it.",
        "Some new uses are unsafe because of material history or physical limits. Chemical and fuel containers never become food or water containers. Salvaged material should not be used for fire, overhead loads, pressure or mains electricity unless it was made for that use. When a safe use does not fit, recycling or proper disposal is the right answer.",
    ],
    [
        ("upcycling", "Turning a safe salvaged item into something useful without breaking it down. Check material history, strength and safe uses first."),
        ("material history", "What an item was made for and what it held or touched before you found it. Unknown history makes it a walk-away risk for food, heat or water."),
        ("waste hierarchy", "EPA's order of waste choices: reduce and reuse first, then recycle and compost, then disposal."),
    ],
    [
        ("Which is the safest first reuse choice for a salvaged item?", "Reuse it for the same job it was made for, after cleaning and checking it."),
        ("Why can't a bucket that held driveway cleaner be used for drinking water?", "Plastic absorbs chemicals from what it held, and washing may not remove them. Use a food-grade container."),
        ("When is recycling or disposal the right answer instead of reuse?", "When the material held chemicals, is unknown or weakened, or the planned use involves food, heat, load, pressure or mains electricity it was not made for."),
        ("What should you check before choosing an upcycle?", "What the item was made for, what it held or touched, whether it is cracked or moldy, and whether the material suits the new job."),
    ],
    (
        "You find a clean glass pickle jar, a plastic bucket that held weed killer and a solid untreated wooden crate. Reuse, recycle, or walk away, and why?",
        "Reuse the jar for dry food and the crate for storage after checking both. Walk away from reusing the bucket for food or water: recycle or dispose of it as local rules allow.",
        "Food-grade glass and clean wood are safe for storage. Chemical plastic is never a food or water container.",
    ),
    [
        "Reusing chemical or fuel containers for food and water.",
        "Using unknown wood or plastic near heat or fire.",
        "Forcing a weak or cracked item into a load-bearing job.",
    ],
    [
        "Ask what the item was made for and what it held.",
        "Clean it and check for cracks, damage, mold or contamination.",
        "Prefer reuse for the same job.",
        "Reject use for food, fire, overhead load, pressure or mains electricity unless made for it.",
        "Choose repair, recycling, household hazardous waste or trash when reuse does not fit.",
    ],
)

STUDY_GUIDES["recycling-disposal-right-answer"] = _g(
    2,
    [
        "Recycling works only when the right things go in the bin. EPA says to check local rules, keep recyclables clean and dry, and keep food, liquids, plastic bags and wraps out. Tanglers such as cords, hoses, string lights and rope wrap around sorting gears and can shut a plant down.",
        "Some items are never trash or recycling: batteries, paint, chemicals, pressurized cans, fuel and most e-waste need a special collection point or household hazardous waste site. When an item is soiled, broken, mixed-material or not on your local list, disposal is the right answer. When in doubt, throw it out.",
    ],
    [
        ("wishcycling", "Putting an item in the recycling bin hoping it will be recycled even though your local program may not accept it. It can spoil a whole load."),
        ("tangler", "A long or stretchy item such as a bag, cord, rope or string of lights that wraps around recycling sorting gears."),
        ("household hazardous waste", "Leftover household products that can harm people or the environment and need a special collection point."),
        ("waste hierarchy", "EPA's waste order: reduce and reuse first, then recycle and compost, then disposal."),
    ],
    [
        ("What are three tanglers that should stay out of the recycling bin?", "Plastic bags, cords or hoses, and string lights or rope."),
        ("Which three items belong in household hazardous waste, not the bin?", "Paint, fuel or chemicals, and batteries or pressurized cans; take them to a household hazardous waste site or special collection."),
        ("Why is a greasy pizza box liner not good for paper recycling?", "Grease and food spoil the paper recycling process. Recycle the clean top if local rules allow and trash the greasy liner."),
        ("What does 'when in doubt, throw it out' protect?", "It protects the recycling load and the workers and machines that sort it from contamination and jams."),
    ],
    (
        "You have an empty aerosol can, a broken ceramic mug, a dead rechargeable battery and a clean glass jar. Reuse, recycle, or walk away from the bin, and why?",
        "Reuse or recycle the clean jar where local rules accept it; trash the broken mug wrapped safely; follow local rules for the aerosol can; take the battery to a battery drop-off. Do not put the battery or mug in the recycling bin.",
        "Ceramics are not container glass, batteries cause fires and need a collection point, and aerosol cans need local rule checks.",
    ),
    [
        "Putting anything into recycling to avoid the trash.",
        "Leaving food or liquid in containers.",
        "Trashing batteries, paint, chemicals or tanks.",
    ],
    [
        "Check local accepted lists.",
        "Keep recyclables clean, dry and loose.",
        "Keep tanglers like bags, cords and string lights out.",
        "Use household hazardous waste or a certified recycler for batteries, chemicals, tanks and e-waste.",
        "When in doubt, throw it out.",
    ],
)

# ---------------------------------------------------------------------------
# Scavenging Level 3
# ---------------------------------------------------------------------------
STUDY_GUIDES["scavenging-upcycle-plan"] = _g(
    3,
    [
        "A safe upcycle starts with a written plan. List the salvaged material, its history, the new use, the load or conditions it must handle, your protective equipment, the test you will do and the fallback if a part fails. A simple low-load design is safer than a clever one.",
        "Keep salvaged material away from food, fire, overhead loads, pressure and mains electricity unless it was made for that use. Test the finished item gently and slowly. If a part cracks, wobbles, smells or fails, fix it properly with the right fastener or recycle it.",
    ],
    [
        ("upcycling", "Turning a safe salvaged item into something useful without breaking it down. Check material history, strength and safe uses first."),
        ("material history", "What an item was made for and what it held or touched before you found it."),
        ("salvage", "Useful material or parts recovered from waste. Check condition and safety before reuse."),
    ],
    [
        ("What five things belong in an upcycle plan?", "The material and its history, the new use and load, PPE, the test, and the fallback route if a part fails."),
        ("Which four uses are off limits for salvaged material?", "Food contact, fire or high heat, overhead or heavy loads, and pressure or mains electricity unless the material was made for it."),
        ("What do you do if a planned upcycle fails a gentle test?", "Stop using it, find and fix the fault with the right fastener or part, or recycle or dispose of it."),
        ("Why keep the design simple?", "Simple designs have fewer joints and loads that can fail, and they are easier to inspect and test safely."),
    ],
    (
        "You want to build a porch step from salvaged wood of unknown origin and a rocket stove from a painted car rim and an old fridge shell. Reuse, recycle, or walk away, and why?",
        "Walk away from both plans as designed: unknown wood may be treated or weakened, and coated metal or fridge liners can give off harmful fumes when heated. Choose clean known wood and a qualified design for steps, and do not build a stove from those parts.",
        "Unknown coatings and fridge liners are a fire and fume hazard. Reuse only clean, known materials for simple, low-load jobs.",
    ),
    [
        "Building a combustion appliance from unknown salvaged metal or liners.",
        "Using scrap for a step, shelf or bike rack without checking load and fasteners.",
        "Skipping the gentle test before real use.",
    ],
    [
        "Write the material, history, use and load.",
        "Keep clear of food, fire, overhead loads, pressure and mains electricity.",
        "Wear PPE and build simply.",
        "Test gently and slowly.",
        "Fix cracked or failed parts properly, or recycle or dispose of them.",
    ],
)

STUDY_GUIDES["scavenging-recycling-capstone"] = _g(
    3,
    [
        "The capstone proves you can sort a mixed pile safely and explain your choices. Use clean safe household items and picture cards for hazards, never real damaged batteries, chemicals or asbestos. Brief the group on the stop line first.",
        "For each item, name the path: reuse, repair, recycle, household hazardous waste, e-waste or trash. Give one reason and state the stop line for each hazard card. Debrief one unsure or wrong call, update your local rules card and teach one rule back to a partner.",
    ],
    [
        ("wishcycling", "Putting an item in the recycling bin hoping it will be recycled even though your local program may not accept it."),
        ("household hazardous waste", "Leftover household products that can harm people or the environment and need a special collection point."),
        ("e-waste", "Used electronics. Reuse or repair working items, delete data, remove batteries and use a certified recycler."),
        ("salvage", "Useful material or parts recovered from waste. Check condition and safety before reuse."),
    ],
    [
        ("What props are safe for a sort drill?", "Clean safe household items and picture cards for hazards. Never real damaged batteries, chemicals, tanks or asbestos."),
        ("What is the right path for a clean glass jar and a greasy pizza box liner?", "Reuse or recycle the jar where local rules accept it; put the greasy liner in the trash and recycle the clean box top if allowed."),
        ("Where does a CRT monitor go?", "A certified electronics recycler or local e-waste collection, because the glass contains lead. Never break or trash it."),
        ("What do you do in the debrief?", "Name one gap or unsure call, fix it on your rules card and teach one rule back."),
    ],
    (
        "A drill partner puts a moldy pillow and a CRT monitor in the trash bin. Reuse, recycle, or walk away, and why?",
        "Correct the calls: the moldy pillow is porous mold and is discarded as local rules allow, while the CRT monitor must go to a certified e-waste recycler because of lead glass. Walk away from the trash bin for the CRT.",
        "Porous moldy items are discarded, but CRTs contain lead and need a certified electronics route.",
    ),
    [
        "Using real hazardous items as practice props.",
        "Skipping the reason for each decision.",
        "Debriefing without fixing a gap or updating local rules.",
    ],
    [
        "Brief the stop line and use safe props only.",
        "Give every item a path and a reason.",
        "State the stop line for each hazard card.",
        "Debrief one unsure call and update the rules card.",
        "Teach one rule back to a partner.",
    ],
)

# ---------------------------------------------------------------------------
# Repair ladder
# ---------------------------------------------------------------------------
STUDY_GUIDES["repair-decision"] = _g(
    0,
    [
        "Not every broken item should be repaired, and not every repair is safe for a beginner. Start by finding the failed part and reading the manual. Check for a safety recall, clean the item and look for heat marks, damaged cords, cracks or leaks.",
        "A simple safe repair with the right part is worth doing. Mains wiring, fuel or pressure systems, sealed appliances and damaged safety parts are stop lines. Use a qualified professional for those or replace the item.",
    ],
    [
        ("troubleshooting", "Finding a failed part by checking one likely cause at a time."),
        ("spare part", "A known-good replacement part kept ready for a repair."),
        ("stop rule", "A limit you set before you start: pause and get qualified help when you reach it."),
    ],
    [
        ("What is the first step before deciding to repair or replace?", "Find the failed part and read the manual, then check for recalls and safety damage."),
        ("What damage signs mean an item should not go back into service?", "A burning smell, heat marks, damaged cord, cracked frame, leaking fluid or a failed safety part."),
        ("Which two repairs should a beginner leave to a qualified professional?", "Mains wiring, gas or fuel appliances, pressure systems, sealed appliances and damaged safety parts."),
        ("When is replacement the better choice?", "When the repair is beyond your skill, the safety part failed, the part is unavailable or the item is unsafe to test."),
    ],
    (
        "A lamp with a damaged cord and a second-hand toaster that trips the outlet are on your bench. Repair or walk away, and why?",
        "The lamp may be a simple maker-cord replacement or retirement; walk away from repairing the toaster yourself because it is a mains heating appliance and needs a qualified electrician or replacement.",
        "A simple cord swap can be safe; heating appliances and tripping outlets are mains stop lines.",
    ),
    [
        "Opening a mains appliance to 'take a look'.",
        "Ignoring a recall or a burning smell.",
        "Replacing a fuse or safety part with a higher-rated one.",
    ],
    [
        "Find the failed part and read the manual.",
        "Check for recalls and safety damage.",
        "Compare a simple safe repair with replacement.",
        "Stop for mains, fuel, pressure, sealed units or failed safety parts.",
        "Use a qualified professional when the repair is beyond your skill.",
    ],
)

STUDY_GUIDES["repair-troubleshooting"] = _g(
    1,
    [
        "Troubleshooting finds the failed part by checking one likely cause at a time. Work unplugged and unpowered on low-voltage items only. Start with a visual check: look for heat marks, damaged insulation, water or rust near electrics, a blown fuse or a loose connection.",
        "Change one thing, then retest on a known source and write the result. If the fault involves mains, gas, pressure, smoke, swelling batteries or heat, stop, disconnect if safe and call a qualified technician.",
    ],
    [
        ("troubleshooting", "Finding a failed part by checking one likely cause at a time."),
        ("multimeter", "A meter that measures voltage, current or resistance. Check it on a known source and pick the right range."),
        ("low-voltage", "A small-voltage circuit such as a battery project. It still needs correct wiring, fuses and checks."),
    ],
    [
        ("Why change only one thing at a time?", "Then you know which change caused the result, and you avoid creating a second fault."),
        ("What do you do before touching a circuit?", "Unplug it or remove power, and work only on low-voltage items at this level."),
        ("How do you verify a meter before measuring?", "Check it on a known good source such as a battery you trust."),
        ("What fault signs mean stop?", "Burning smell, heat, smoke, water near electrics, a swelling battery or anything mains-powered."),
    ],
    (
        "A battery toy will not turn on. The battery contacts look green and the switch feels loose. Repair or walk away, and why?",
        "Repair is reasonable at low voltage: remove the batteries, clean and dry the contacts, check the switch and retest with known-good batteries. Walk away if the switch is cracked, the wires are broken or the battery is hot or swollen.",
        "Low-voltage cleaning and a switch check are safe beginner repairs; heat, swelling or broken wiring is a stop line.",
    ),
    [
        "Probing a powered mains circuit.",
        "Changing three parts at once and guessing which fixed it.",
        "Ignoring a burning smell or swollen battery.",
    ],
    [
        "Unplug and work only on low-voltage items.",
        "Do a visual check first.",
        "Change one thing at a time.",
        "Retest on a known source and write the result.",
        "Stop for mains, gas, pressure, smoke or heat and call a qualified technician.",
    ],
)

STUDY_GUIDES["repair-parts-manuals"] = _g(
    2,
    [
        "The right part is a safety part. A substitute with the wrong voltage, current, temperature rating, thread or size can overheat, strip threads or fail under load. Use the maker manual and exact or clearly approved equivalent parts.",
        "Match ratings and thread by hand before tightening and test gently. Safety-critical parts such as heating elements, fuses, gas or pressure parts and mains components need the maker's exact approved part or a qualified professional.",
    ],
    [
        ("spare part", "A known-good replacement part kept ready for a repair."),
        ("torque", "The turning force on a fastener. Too little can loosen and too much can strip or break it."),
        ("thread", "The spiral ridge on a screw or bolt. Match thread and size before tightening."),
    ],
    [
        ("What ratings must match when choosing a part?", "Voltage, current, temperature rating, dimensions and thread, plus the maker's approved part number."),
        ("How do you check a bolt and nut belong together?", "Thread them together by hand first. They should turn smoothly without binding."),
        ("What parts are safety-critical and need the exact maker part or a professional?", "Heating elements, fuses or breakers, gas and pressure parts and mains components."),
        ("Why test a repair gently?", "A gentle test shows if a part binds, leaks or heats before the item is used under full load."),
    ],
    (
        "Your charger needs a new power adapter and you have a spare one from a different device with lower output. Reuse, replace, or walk away, and why?",
        "Walk away from using the lower-output adapter unless the maker lists it as compatible. Use the exact or approved adapter with matching ratings, or replace the charger.",
        "A mismatched adapter can overheat or fail. Ratings and maker approval decide what is safe.",
    ),
    [
        "Using a higher-rated fuse to stop it blowing again.",
        "Forcing a bolt that binds by hand.",
        "Substituting a generic heating or gas part.",
    ],
    [
        "Read the maker manual and find the exact part number.",
        "Match voltage, current, temperature, size and thread.",
        "Thread fasteners by hand first and tighten snugly.",
        "Test gently and watch for heat, noise or leaks.",
        "Use the maker part or a professional for safety-critical parts.",
    ],
)

STUDY_GUIDES["repair-maintenance-log"] = _g(
    3,
    [
        "A maintenance log turns care into a habit. Write the date, what you checked, what you found and what you did. Check before problems start: noise, heat, vibration, leaks, loose fasteners, frayed cords and worn parts.",
        "Fix what is safe at your level with the right parts, and refer brakes, cracked frames, fuel, gas and mains faults to a qualified professional. Record the referral and keep the equipment out of use until it is fixed.",
    ],
    [
        ("troubleshooting", "Finding a failed part by checking one likely cause at a time."),
        ("spare part", "A known-good replacement part kept ready for a repair."),
        ("stop rule", "A limit you set before you start: pause and get qualified help when you reach it."),
    ],
    [
        ("What four things belong in a maintenance log entry?", "The date, what you checked, what you found and what you did or who you referred it to."),
        ("Which four warning signs should a maintenance check catch?", "Noise, heat, vibration, leaks, loose fasteners, frayed cords or worn parts."),
        ("Which faults go to a qualified professional?", "Brakes, cracked frames, fuel, gas, pressure and mains faults."),
        ("What do you do with equipment that fails a safety check?", "Take it out of use, tag it, record the fault and get it repaired by a qualified person or retire it."),
    ],
    (
        "Your bike log shows the brakes felt soft last ride and the front wheel quick-release is loose. Fix it yourself or walk away, and why?",
        "Walk away from riding it: brakes and steering are safety-critical. Tighten only what the manual says and have a qualified bike shop check the brakes before riding again.",
        "Brake and wheel faults can cause a crash. Record the fault, keep the bike out of use and use a qualified mechanic.",
    ),
    [
        "Riding or using equipment with a recorded safety fault.",
        "Recording a fault and forgetting to refer it.",
        "Adjusting brakes or gas parts without training.",
    ],
    [
        "Log date, check, finding and action.",
        "Check for noise, heat, vibration, leaks, loose parts and frayed cords.",
        "Fix safe items with the right parts.",
        "Stop and refer brakes, cracks, fuel, gas and mains faults.",
        "Tag failed equipment out of use and set the next check date.",
    ],
)


STUDY_GUIDES["scavenging-material-sorting"] = _g(
    1,
    [
        "Sorting turns a mixed pile into useful groups: wood, metal, fasteners, fabric, glass and wire. Work in good light with gloves, keep clean and dirty items apart and put hazards into a separate sealed tub before they touch anything else.",
        "Clean items can be sorted by material and condition. Soiled, moldy or unknown items are not sorting projects: they need cleaning, testing, recycling or the walk-away route. Wash your hands when you finish.",
    ],
    [
        ("sorting", "Grouping recovered items by material, condition and safe use."),
        ("salvage", "Useful material or parts recovered from waste. Check condition and safety before reuse."),
        ("contamination", "Harmful germs, chemicals or dirt in or on an item. Clean and check it before reuse."),
    ],
    [
        ("How should you sort salvage?", "By material and condition, in good light, with gloves and a separate sealed tub for hazards."),
        ("What do you do with a bent or cracked fastener?", "Keep it out of critical repairs and recycle the metal; do not reuse a damaged fastener under load."),
        ("Why keep clean and dirty items apart?", "Dirt, germs and rust spread from dirty items to clean ones and make them unsafe or unusable."),
        ("What should you do after sorting?", "Wash your hands with soap and water."),
    ],
    (
        "A mixed pile holds clean jars, rusty bolts, a taped battery, a damp moldy cloth and a flexible metal strap. Reuse, recycle, or walk away, and why?",
        "Reuse the clean jars after washing, recycle the sound scrap metal, keep the bent rusty bolts out of critical repairs and recycle them, and walk away from the taped battery and moldy cloth by routing them to battery and trash disposal.",
        "Clean material is sortable; damaged fasteners can be recycled but not trusted; the battery and moldy cloth are hazards that need their own route.",
    ),
    [
        "Mixing hazards with clean material in one bin.",
        "Reusing bent or cracked fasteners in critical repairs.",
        "Sorting moldy or sharp material without gloves and a separate tub.",
    ],
    [
        "Sort in good light with gloves.",
        "Keep a separate sealed tub for hazards.",
        "Group by material and condition.",
        "Reject damaged fasteners and contaminated items.",
        "Wash hands when done.",
    ],
)

STUDY_GUIDES["scavenging-tool-and-fastener-rescue"] = _g(
    2,
    [
        "Tools and fasteners are worth rescuing when they are sound. Inspect each tool for cracks, deep rust, bent shafts and loose handles. Clean and oil sound metal tools, and retire any cutting tool with a cracked edge or power tool with a damaged cord.",
        "Match bolts and nuts by hand before tightening: they should turn smoothly with the right thread and size. Keep a known-good spare of common sizes. A tool that slips, wobbles or fails a gentle test is not saved; recycle or dispose of it.",
    ],
    [
        ("salvage", "Useful material or parts recovered from waste. Check condition and safety before reuse."),
        ("torque", "The turning force on a fastener. Too little can loosen and too much can strip or break it."),
        ("thread", "The spiral ridge on a screw or bolt. Match thread and size before tightening."),
    ],
    [
        ("What damage signs mean a tool should be retired?", "Cracks, deep rust, bent shafts, loose handles, a cracked cutting edge or a damaged power-tool cord."),
        ("How do you test whether a bolt and nut belong together?", "Thread them together by hand. They should turn smoothly without binding."),
        ("How should sound metal tools be stored?", "Clean, dry, lightly oiled and kept off the floor in a labeled spot."),
        ("Why wear eye protection when rescuing tools and fasteners?", "Rust flakes, metal chips and springy parts can fly toward your eyes."),
    ],
    (
        "You find a chipped chisel, a box of clean bolts, a cracked hammer handle and a rusty but sound wrench. Reuse, recycle, or walk away, and why?",
        "Reuse the clean bolts and the sound wrench after cleaning and oiling. Walk away from the chipped chisel as a cutting tool and retire it; replace the hammer handle properly rather than reusing the cracked one.",
        "Sound tools and fasteners are worth saving. Cracked cutting edges and handles can fail and injure you, so retire or replace them.",
    ),
    [
        "Using a chipped or mushroomed tool anyway.",
        "Forcing mismatched fasteners or reusing bent bolts under load.",
        "Skipping eye protection around rusty or springy metal.",
    ],
    [
        "Inspect for cracks, deep rust, bends and loose handles.",
        "Wear eye protection and gloves.",
        "Clean and oil sound metal tools.",
        "Match fasteners by thread and size by hand.",
        "Retire cracked cutting edges and damaged handles.",
    ],
)

STUDY_GUIDES["scavenging-upcycling-project"] = _g(
    3,
    [
        "An upcycling project turns safe salvage into something useful. Start with clean, known material and a simple design. Build with the right fasteners, wear eye and hand protection and test the finished item gently and slowly before real use.",
        "Some projects should not be built from salvaged parts. Keep salvage away from food, fire, overhead loads, pressure and mains electricity unless the material was made for that use. If a part cracks, wobbles or fails the test, fix it properly or recycle it.",
    ],
    [
        ("upcycling", "Turning a safe salvaged item into something useful without breaking it down. Check material history, strength and safe uses first."),
        ("salvage", "Useful material or parts recovered from waste. Check condition and safety before reuse."),
        ("material history", "What an item was made for and what it held or touched before you found it."),
    ],
    [
        ("What should you know before using a salvaged part in a project?", "What it was made for, what it held or touched and whether it is strong enough for the new job."),
        ("Which three projects are off limits for salvaged material?", "Any food-contact item, any fire or heat appliance, and any overhead or heavy-load structure or mains electrical item unless made for it."),
        ("What do you do if the finished item wobbles or cracks in a gentle test?", "Stop using it, fix the fault with the right part or recycle it."),
        ("Why test gently before real use?", "A gentle test shows whether joints, loads and materials hold without exposing you to a sudden failure."),
    ],
    (
        "You have a clean wooden crate, rope and an old shelf bracket with surface rust. You want to build a porch step and a food shelf from a painted pallet. Reuse, recycle, or walk away, and why?",
        "Reuse the clean crate for storage after checking it, clean and inspect the bracket or recycle it if weakened. Walk away from the porch-step and food-shelf plans with unknown or painted wood; choose clean, known material for loads and keep food away from unknown coatings.",
        "Simple low-load storage is a good upcycle. Load-bearing steps and food surfaces need known, sound material.",
    ),
    [
        "Using unknown or painted wood for food or structural projects.",
        "Skipping a gentle test before loading the item.",
        "Building a heat or pressure project from salvaged parts.",
    ],
    [
        "Use clean, known material.",
        "Keep the design simple and match the fastener to the load.",
        "Wear eye and hand protection.",
        "Test gently before real use.",
        "Fix or recycle any part that cracks or fails.",
    ],
)

# ---------------------------------------------------------------------------
# Level self-tests for the Scavenging and Recycling ladder
# ---------------------------------------------------------------------------
LEVEL_SELF_TESTS: Dict[int, Dict[str, Any]] = {
    0: {
        "level": 0,
        "title": "Level 0 self-test: safe salvage, materials and recycling right",
        "topics": ["scavenging-safe-salvage", "scavenging-identify-materials", "recycling-reduce-reuse-recycle"],
        "questions": _qa([
            ("What is the first step before taking anything from a salvage pile?", "Ask the owner for permission, then look for hazards before you touch."),
            ("Which three materials are easy to clean and reuse?", "Metal, glass, solid wood and hard plastic are good examples."),
            ("What is the waste hierarchy order?", "Reduce and reuse first, then recycle and compost, then disposal."),
            ("What do you do with an unlabeled jug that has liquid in it?", "Leave it alone, keep others away and call household hazardous waste or local authorities. Never open or smell it."),
            ("What does 'when in doubt, throw it out' mean?", "If your local program may not accept an item, put it in the trash so it does not spoil the recycling load."),
        ]),
        "task": "Sort five clean household items by material, fix one wrong item in your recycling bin, and write your walk-away list.",
        "payoff": "You can now sort safe material, spot walk-away items and recycle right.",
    },
    1: {
        "level": 1,
        "title": "Level 1 self-test: cleaning, testing, storage and walk-away hazards",
        "topics": [
            "scavenging-material-sorting",
            "scavenging-clean-decontaminate",
            "scavenging-test-before-reuse",
            "scavenging-sort-and-store",
            "scavenging-hazard-walkaway",
        ],
        "questions": _qa([
            ("How do you clean mold from a hard surface?", "Scrub with detergent and water, then dry it completely, wearing gloves, eye protection and an N95 respirator."),
            ("What do you do with a moldy cushion or carpet?", "Discard it; porous items can hold mold that cleaning cannot reach."),
            ("What do you do with a damaged cord on a reused item?", "Replace it with the correct part or retire the item. Never tape or trim it."),
            ("How should a damaged battery be stored until collection?", "Taped or bagged, apart from other batteries and metal, in a plastic container with sand, cat litter or vermiculite."),
            ("What are five walk-away hazards in salvage?", "Lithium batteries, capacitors, refrigerants, lead paint, asbestos, fuel and chemical containers, pressurized tanks, mold and e-waste."),
        ]),
        "task": "Set up a small cleaning station, inspect three items, label one salvage shelf and make a walk-away poster.",
        "payoff": "You can now clean, check, store and route salvage while naming the hazards to avoid.",
    },
    2: {
        "level": 2,
        "title": "Level 2 self-test: batteries, sealed units, old materials, chemicals and e-waste",
        "topics": [
            "scavenging-tool-and-fastener-rescue",
            "scavenging-hazard-batteries",
            "scavenging-hazard-capacitors-refrigerants",
            "scavenging-hazard-building-materials",
            "scavenging-hazard-chemicals-tanks-mold",
            "scavenging-hazard-e-waste",
            "scavenging-reuse-pathways",
            "recycling-disposal-right-answer",
        ],
        "questions": _qa([
            ("What do you do with a swollen or cracked lithium battery?", "Do not charge, press or carry it loose. Keep it away from flammables in non-flammable storage and call household hazardous waste."),
            ("Why must you never open a microwave or cut a fridge line?", "A microwave can hold a dangerous capacitor charge and the fridge holds refrigerant that must be recovered by a qualified technician."),
            ("Which homes may have lead paint, and what do you do with crumbling old pipe wrap?", "Homes built before 1978 may have lead paint; assume lead and test. Treat crumbling pipe wrap as possible asbestos, leave it alone and call a trained professional."),
            ("What are the rules for a damaged propane cylinder?", "Never use, refill, puncture or trash it. Keep it upright and take it to the supplier or household hazardous waste."),
            ("What should you do before donating or recycling an old phone or laptop?", "Back up and delete personal data, remove batteries where the maker says they come out, and use a certified recycler."),
            ("Where does a CRT monitor go, and why?", "A certified electronics recycler, because its glass contains lead. Never break or trash it."),
            ("Why can't a chemical bucket be reused for drinking water?", "Plastic absorbs chemicals from what it held. Use only food-grade containers for food and water."),
        ]),
        "task": "Build a battery safety box, find your household hazardous waste site, route one old device and write a four-column bin card.",
        "payoff": "You can now handle each common salvage hazard correctly and choose reuse, recycling or disposal with reasons.",
    },
    3: {
        "level": 3,
        "title": "Level 3 self-test: upcycling and the recycling capstone",
        "topics": ["scavenging-upcycling-project", "scavenging-upcycle-plan", "scavenging-recycling-capstone"],
        "questions": _qa([
            ("What belongs in an upcycle plan?", "Material and history, new use and load, PPE, the test and the fallback if a part fails."),
            ("Which four uses are off limits for salvaged material?", "Food contact, fire or high heat, overhead or heavy loads, and pressure or mains electricity unless the material was made for it."),
            ("What props are safe for a sort drill?", "Clean safe household items and picture cards only. Never real damaged batteries, chemicals or asbestos."),
            ("What do you do if a finished item wobbles or cracks?", "Stop using it, fix it properly with the right part or recycle or dispose of it."),
            ("What does a debrief need?", "One gap or unsure call, one fix, an updated rules card and one rule taught back."),
        ]),
        "task": "Write a one-page upcycle plan, run a 15-minute safe sort drill with a partner, debrief one gap and teach one rule back.",
        "payoff": "You can now plan a safe upcycle, lead a salvage sort drill and teach the walk-away rules to others.",
    },
}


def attach_recycling_content(
    topics: Sequence[Dict[str, Any]],
    field_tasks: Dict[str, Dict[str, Any]],
    lessons: Dict[str, Dict[str, Any]],
) -> Dict[str, int]:
    """Attach safety explanations and study guides, and return counts."""
    counts = {"safety_explanations": 0, "study_guides": 0}
    for topic in topics:
        topic_id = str(topic.get("id") or "")
        explanation = _data.SAFETY_EXPLANATIONS.get(topic_id)
        if explanation:
            topic["safety_explanation"] = copy.deepcopy(explanation)
            counts["safety_explanations"] += 1
        if str(topic.get("domain") or "") not in ("scavenging", "repair"):
            continue
        base = STUDY_GUIDES.get(topic_id)
        if not base:
            continue
        guide = copy.deepcopy(base)
        curriculum = topic.get("curriculum") if isinstance(topic.get("curriculum"), dict) else {}
        lesson = lessons.get(topic_id) if isinstance(lessons, dict) else None
        task = field_tasks.get(topic_id) if isinstance(field_tasks, dict) else None
        guide["topic_id"] = topic_id
        guide["title"] = str(topic.get("title") or topic_id)
        guide["objectives"] = [str(item) for item in ((lesson or {}).get("objectives") or curriculum.get("objectives") or []) if str(item).strip()]
        guide["drill"] = {
            "title": str((task or {}).get("title") or curriculum.get("practice") or ""),
            "steps": [str(item) for item in ((task or {}).get("steps") or [])],
            "tools": [str(item) for item in ((task or {}).get("tools") or [])],
        }
        guide["spaced_review"] = [str(item) for item in (curriculum.get("review_prompts") or []) if str(item).strip()]
        guide["payoff"] = str(curriculum.get("payoff") or "")
        guide["next_step"] = str(curriculum.get("next_step") or "")
        guide["level"] = int(topic.get("ladder_level") or base.get("level") or 0)
        guide["stage"] = str(topic.get("stage") or "")
        safety = [str(item) for item in (topic.get("safety") or []) if str(item).strip()]
        if not safety:
            safety = [
                "This is educational practice, not certified trade, medical, legal or drone-operation advice. Follow local rules and use qualified help for real work.",
                "Stop and get help from a qualified professional or local emergency service if anything is outside this lesson's safe beginner scope.",
            ]
        guide["safety"] = safety
        guide["safety_explanation"] = copy.deepcopy(explanation or {})
        guide["source_ids"] = [str(card_id) for card_id in ((topic.get("provenance") or {}).get("source_ids") or [])]
        guide["provenance"] = copy.deepcopy(topic.get("provenance") or {})
        topic["study_guide"] = guide
        counts["study_guides"] += 1
    return counts


def study_guide_for(topic_id: str) -> Optional[Dict[str, Any]]:
    """Return a safe copy of one Scavenging or Repair study guide, or None."""
    guide = STUDY_GUIDES.get(str(topic_id or ""))
    return copy.deepcopy(guide) if guide else None


def self_tests() -> List[Dict[str, Any]]:
    """Return the four Scavenging ladder self-tests in level order."""
    return [copy.deepcopy(LEVEL_SELF_TESTS[level]) for level in sorted(LEVEL_SELF_TESTS)]


def hazard_guides() -> Dict[str, Dict[str, Any]]:
    """Return safe copies of the nine hazard reference cards."""
    return copy.deepcopy(_data.HAZARD_GUIDES)

