"""Survival study-guide content: topics, curriculum, lessons and drills.

Survival is a flagship OffGrid domain.  This module holds the added Survival
topics.  Every topic carries a four-level ladder position, verified source
cards, a hands-on drill and a study guide (in ``learning_survival_study``).
Content is conservative: it teaches recognition, prevention, stabilization
basics and when to call for qualified help.  It gives no advanced medical
procedures, no wild-food identification and no risky beginner tasks.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence


def _topic(
    topic_id: str,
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
        "domain": "survival",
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


SURVIVAL_TOPICS: List[Dict[str, Any]] = [
    _topic(
        "survival-first-five-minutes",
        "Your first five minutes",
        "Use STOP, check danger and breathing, keep the group together and stay where rescuers can find you.",
        "Calm first actions prevent panic and stop a small problem from becoming a rescue.",
        "high",
        5,
        ["stop", "breathe", "danger", "headcount", "stay"],
        safety=[
            "Call local emergency services for any real emergency, breathing trouble, serious bleeding or danger.",
            "Stay put when it is safe; only move away from immediate danger such as fire, flood or falling limbs.",
            "This lesson is recognition and basic stabilization only. Stop and get qualified help for anything beyond it.",
        ],
        prerequisites=["survival-priorities"],
        estimated_minutes=8,
    ),
    _topic(
        "survival-shelter-emergency",
        "Emergency shelter now",
        "Choose safe ground, block wind and rain, insulate from the ground and keep fresh air moving.",
        "Shelter and body heat are a race against time in wind, rain and cold.",
        "high",
        5,
        ["shelter", "ground", "wind", "rain", "ventilation"],
        safety=[
            "Choose high, level ground clear of dead trees, flood channels and unstable structures; do not shelter in them.",
            "Keep fuel, charcoal and stoves outside closed shelters and tents; use insulation and dry layers for warmth because carbon monoxide can kill.",
            "Stop and get qualified help if you cannot get warm, dry and safe.",
        ],
        prerequisites=["survival-priorities"],
        estimated_minutes=12,
    ),
    _topic(
        "survival-water-finding",
        "Find, store and disinfect water",
        "Find a source, clear cloudy water, disinfect it with a rolling boil and store it in clean labeled containers.",
        "Water becomes urgent within days, and clear water is not always safe water.",
        "high",
        5,
        ["water", "boil", "container", "label", "source"],
        safety=[
            "Treat unknown water as unsafe. Boiling kills germs but does not remove harmful chemicals or fuel.",
            "Follow local public-health guidance; bring clear water to a full rolling boil for 1 minute, or 3 minutes above 6,500 feet (CDC).",
            "Stop and get qualified help if the water may contain chemicals, fuel or sewage; use another source.",
        ],
        prerequisites=["survival-priorities"],
        estimated_minutes=12,
    ),
    _topic(
        "survival-fire-basics",
        "Small fire, safe fire",
        "Light and tend a small legal campfire only when conditions are safe, then put it out cold.",
        "A small well-run fire warms and cooks; a careless fire burns land and people.",
        "high",
        5,
        ["clearance", "campfire", "drown", "stir", "cold"],
        safety=[
            "Check local burn bans and rules first. Never light a fire in high wind or where fires are banned.",
            "Keep the fire small and stay with it. Never leave a campfire unattended or burning while you sleep.",
            "Put the fire out cold before leaving: drown, stir, drown and feel with the back of your hand. Stop and get help if a fire spreads.",
        ],
        prerequisites=["fire-safety"],
        estimated_minutes=12,
    ),
    _topic(
        "survival-clothing-layering",
        "Clothing and layering",
        "Use a wicking base layer, an insulating middle layer and a weather shell, and keep spare clothes dry.",
        "Dry layers keep your body warm better than any single thick coat.",
        "medium",
        4,
        ["layers", "wool", "shell", "dry", "cover"],
        safety=[
            "Watch for shivering, confusion and drowsiness; move to warmth and call emergency services for suspected hypothermia.",
            "Change into dry layers and warm up with food, warm drinks and shelter; never wait in wet clothes or use alcohol to warm up.",
            "Stop and get qualified help if you cannot get dry and warm.",
        ],
        prerequisites=["survival-priorities"],
        estimated_minutes=8,
    ),
    _topic(
        "survival-tools-knife-safety",
        "Tools and knife safety",
        "Inspect, open, use and store a simple knife and hand tools without cuts.",
        "A sharp, well-kept tool is safer than a dull one used carelessly.",
        "medium",
        4,
        ["knife", "edge", "sheath", "inspect", "cut"],
        safety=[
            "Cut away from your body and keep hands behind the cutting edge. Close and sheath a knife before walking.",
            "Check local knife rules before carrying one in public or on park land.",
            "Replace or repair damaged or loose tools before use; stop and get help for any deep cut or stuck blade.",
        ],
        prerequisites=["survival-priorities"],
        estimated_minutes=9,
    ),
    _topic(
        "survival-navigation-route",
        "Navigation and route cards",
        "Orient a map, set a bearing, count distance and leave a route card with a trusted contact.",
        "A route plan and a simple bearing keep you found and on track without a working phone.",
        "medium",
        4,
        ["route", "bearing", "distance", "landmark", "contact"],
        safety=[
            "Share a route card with someone who is not on the trip, and carry water, warm clothes and weather protection.",
            "If lost and safe, stay put. If you must self-rescue, use a map, compass and known landmarks.",
            "Call local emergency services if you cannot retrace your steps safely.",
        ],
        prerequisites=["survival-signaling"],
        estimated_minutes=12,
    ),
    _topic(
        "survival-weather-awareness",
        "Weather awareness outdoors",
        "Read the official forecast, watch sky and wind, and move before lightning, flood, heat or cold.",
        "Weather decides shelter, water and travel choices more than any gadget.",
        "high",
        5,
        ["forecast", "lightning", "flood", "heat", "turn-back"],
        safety=[
            "When thunder roars, go indoors: a substantial building or a hard-topped vehicle with windows up. Stay at least 30 minutes after the last thunder (NWS).",
            "Never walk or drive through flood water. Move to higher ground when officials warn of flash flooding.",
            "Heat stroke or severe cold exposure is an emergency: call local emergency services and follow dispatcher guidance.",
        ],
        prerequisites=["survival-exposure-protection"],
        estimated_minutes=11,
    ),
    _topic(
        "survival-food-foraging-limits",
        "Food, cooking and foraging limits",
        "Plan shelf-stable food, cook it safely and never eat wild plants or mushrooms without expert identification.",
        "Food matters for morale and energy, but fear of hunger causes more harm than hunger does.",
        "high",
        4,
        ["food", "cook", "forage", "expert", "label"],
        safety=[
            "Eat wild plants, berries or mushrooms only when a local expert has identified them; if in doubt, leave them and eat stored food. Identification apps are not enough.",
            "Cook with a fuel stove outdoors only and keep raw and cooked food apart. Discard food left in the danger zone too long.",
            "If someone eats a wild plant or mushroom, call poison control or local emergency services at once.",
        ],
        prerequisites=["survival-priorities"],
        estimated_minutes=12,
    ),
    _topic(
        "survival-hygiene-sanitation",
        "Hygiene and sanitation in the field",
        "Wash hands, bury human waste away from water and camp, pack out trash and keep food away from animals.",
        "Illness ruins a trip faster than cold, and dirty hands spread germs quickly.",
        "medium",
        3,
        ["handwash", "cathole", "trash", "away", "store"],
        safety=[
            "Wash hands with soap and water for at least 20 seconds, or use an alcohol-based hand sanitizer when water is not available (CDC).",
            "If you must bury human waste, use a hole 6 to 8 inches deep at least 200 feet from water, camp and trails, and pack out trash and toilet paper when possible (USDA Forest Service / Leave No Trace).",
            "Follow local land rules; do not dig where rules forbid it or near water sources.",
        ],
        prerequisites=["survival-priorities"],
        estimated_minutes=9,
    ),
    _topic(
        "survival-first-aid-response",
        "First aid basics and getting help",
        "Check danger, call for help, stop serious bleeding with firm direct pressure and keep the person calm and warm.",
        "The first few minutes and a clear call for help save lives.",
        "high",
        5,
        ["danger", "call", "pressure", "warm", "dispatcher"],
        safety=[
            "This is not medical diagnosis or treatment. Call local emergency services for serious injury, breathing trouble or unconsciousness.",
            "Use gloves or a barrier for blood, apply firm direct pressure and keep the person calm and warm. Follow dispatcher instructions.",
            "Know your limits: training from a local Red Cross, health service or certified instructor is the next step.",
        ],
        prerequisites=["first-aid-basics"],
        estimated_minutes=11,
    ),
    _topic(
        "survival-vehicle-breakdown",
        "Vehicle breakdown and stuck",
        "Pull off safely, stay with the vehicle when safe, call for help and protect yourself from cold and heat.",
        "Staying found and sheltered is safer than walking into traffic or bad weather.",
        "high",
        4,
        ["vehicle", "hazard", "stay", "exhaust", "call"],
        safety=[
            "Move off the road if possible, turn on hazard lights and call for help from a safe place. Do not stand in traffic.",
            "In snow or extreme cold, stay in the vehicle unless you see a safe building close by. Run the engine only in short bursts and keep the exhaust pipe clear of snow to prevent carbon monoxide poisoning (NWS / Ready.gov).",
            "Carbon monoxide is invisible and odorless. If anyone feels dizzy, sick or sleepy, get everyone to fresh air and call emergency services.",
        ],
        prerequisites=["survival-priorities"],
        estimated_minutes=10,
    ),
    _topic(
        "survival-kits-and-checklists",
        "Home, vehicle and go-bag kits",
        "Build, store and rotate kits for home, vehicle and carry, with a printed checklist.",
        "A kit is only useful when it is complete, in date and somewhere you can find it in the dark.",
        "medium",
        5,
        ["kit", "water", "checklist", "rotate", "go-bag"],
        safety=[
            "Store at least one gallon of water per person per day for several days for drinking and sanitation, and review your kit at least once a year (Ready.gov).",
            "Keep medicines, fuel-burning stoves and tools out of reach of children; never run a generator or grill indoors.",
            "Follow local rules for storing fuel and for taking supplies to a shelter.",
        ],
        prerequisites=["survival-first-five-minutes", "planning-emergency"],
        estimated_minutes=12,
    ),
    _topic(
        "survival-vehicle-rv-safety",
        "RV and vehicle fuel safety",
        "Prevent carbon monoxide and propane leaks, respond safely to alarms and keep fuel systems out of closed spaces.",
        "RV cabins and vehicles are small enclosed spaces where invisible gas or leaking propane can become deadly fast.",
        "high",
        5,
        ["rv", "propane", "carbon monoxide", "alarm", "fresh air"],
        safety=[
            "Run generators, charcoal grills and fuel-burning heaters outdoors only, away from windows, doors and vents; never use them inside an RV, vehicle, garage or tent because carbon monoxide is invisible and odorless.",
            "If a CO alarm sounds, get everyone outside to fresh air and call emergency services. Do not re-enter until responders say it is safe (CPSC).",
            "If you smell propane, make no flames or sparks, do not operate switches or phones, get everyone out, shut the tank valve only if safe, and call your propane supplier or your local emergency number (911 in the U.S.) from a safe distance (PERC).",
        ],
        prerequisites=["survival-vehicle-breakdown"],
        estimated_minutes=12,
    ),
    _topic(
        "survival-study-capstone",
        "Survival readiness capstone",
        "Run a home readiness review, test a small drill and teach one survival rule back to a friend.",
        "Readiness is proven by practice, not by reading alone.",
        "medium",
        5,
        ["review", "drill", "teach", "kit", "plan"],
        safety=[
            "Keep drills daylight, supervised and in a known safe area. Stop at once for real danger, bad weather or injury.",
            "Never practice fire, blade or medical skills on a live person; use paper, empty containers or a certified class.",
            "Call local emergency services for any real emergency.",
        ],
        prerequisites=["survival-group-drill", "survival-kits-and-checklists"],
        estimated_minutes=15,
    ),
]


LADDER: Dict[str, tuple] = {
    "survival-first-five-minutes": (0, ["survival-priorities"], "Next: Emergency shelter now, because shelter and body heat come first."),
    "survival-shelter-emergency": (1, ["survival-priorities"], "Next: Find, store and disinfect water, then practice a small safe fire."),
    "survival-water-finding": (1, ["survival-priorities"], "Next: Small fire, safe fire, then clothing and layering."),
    "survival-fire-basics": (1, ["fire-safety"], "Next: Clothing and layering, tools and knife safety, then navigation."),
    "survival-clothing-layering": (1, ["survival-priorities"], "Next: Tools and knife safety, then exposure protection at Level 2."),
    "survival-tools-knife-safety": (1, ["survival-priorities"], "Next: Navigation and route cards, then weather awareness."),
    "survival-navigation-route": (2, ["survival-signaling"], "Next: Weather awareness, then food, hygiene and first aid basics."),
    "survival-weather-awareness": (2, ["survival-exposure-protection"], "Next: Food, cooking and foraging limits, then the vehicle breakdown lesson."),
    "survival-food-foraging-limits": (2, ["survival-priorities"], "Next: Hygiene and sanitation, then first aid basics and getting help."),
    "survival-hygiene-sanitation": (2, ["survival-priorities"], "Next: First aid basics and getting help."),
    "survival-first-aid-response": (2, ["first-aid-basics"], "Next: Vehicle breakdown and stuck, then the Level 3 drills."),
    "survival-vehicle-breakdown": (2, ["survival-priorities"], "Next: Home, vehicle and go-bag kits, then RV and fuel safety."),
    "survival-kits-and-checklists": (3, ["survival-first-five-minutes", "planning-emergency"], "Next: RV and vehicle fuel safety, then the readiness capstone."),
    "survival-vehicle-rv-safety": (3, ["survival-vehicle-breakdown"], "Next: Run the survival readiness capstone and teach one rule back."),
    "survival-study-capstone": (3, ["survival-group-drill", "survival-kits-and-checklists"], "Next: Repeat the drill each season and update your kit and route card."),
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


SURVIVAL_CURRICULUM: Dict[str, Dict[str, Any]] = {
    "survival-first-five-minutes": _cur(
        "Use STOP (Stop, Think, Observe, Plan), check danger and stay found.",
        "Write a first-five-minutes card and practice a whistle signal with a friend.",
        "Say the four STOP steps and the first three actions after realizing you are lost.",
        "Run a 5-minute lost-in-a-store or lost-on-a-trail tabletop drill with a partner.",
        "You can slow down, check danger and make yourself easy to find in the first five minutes.",
        ["What does STOP stand for?", "When should you stay put, and when must you move?"],
        ["fs-lost", "ready-plan", "nps-navigation"],
    ),
    "survival-shelter-emergency": _cur(
        "Choose safe ground, block wind and rain, insulate from the ground and keep ventilation.",
        "Set up a low tarp or plastic-sheet shelter in a safe yard spot and add ground insulation.",
        "Name three shelter-site hazards and the one rule about fuel stoves inside shelters.",
        "Build and sleep-test (indoors or safely outdoors) a simple shelter and write a checklist.",
        "You can build a safer emergency shelter from a sheet or tarp and common materials.",
        ["Why insulate from the ground?", "Why does a closed shelter need fresh air?"],
        ["ready-shelter", "nws-safety", "cpsc-co"],
    ),
    "survival-water-finding": _cur(
        "Clear cloudy water, disinfect with a rolling boil and store it clean.",
        "Filter cloudy water through a clean cloth, boil it, cool it and label the container.",
        "State the CDC boiling time and when it changes.",
        "Make a household water plan with clean and dirty containers and one labeled reserve.",
        "You can make unknown water safer to drink and store it without recontamination.",
        ["What does boiling not remove?", "Why keep clean and dirty containers apart?"],
        ["cdc-healthy-water", "who-water", "ready-kit"],
    ),
    "survival-fire-basics": _cur(
        "Check burn rules and clearance, keep a small fire, and put it out cold.",
        "Measure a safe fire site and write the drown-stir-drown-feel card without lighting a flame.",
        "Name four things to check before any campfire and the final test before leaving.",
        "Plan a legal supervised campfire with a water bucket and shovel, or audit a fire ring at home.",
        "You can decide whether a campfire is safe and put one out completely.",
        ["How far should a fire be from tents and gear?", "How do you test that a fire is out?"],
        ["smokey-campfire", "usfa-prevention", "nfpa-home"],
    ),
    "survival-clothing-layering": _cur(
        "Use three layers and keep spare dry clothes.",
        "Pull three layers from your closet, test the outer layer, and pack spare socks, hat and gloves.",
        "Name the job of each layer and one material to keep dry.",
        "Build a small dry-clothes kit for your bag or vehicle and label it.",
        "You can dress for cold, wind and rain with layers you already own.",
        ["What does the middle layer do?", "Why is wet cotton a poor cold-weather layer?"],
        ["fema-winter", "nws-safety", "ready-shelter"],
    ),
    "survival-tools-knife-safety": _cur(
        "Use a sharp tool safely and keep hands behind the edge.",
        "Inspect a knife or hand tool, cut paper away from your body, then clean and sheath it.",
        "Name the rule about the direction of the blade and the storage rule.",
        "Give one hand tool a safety check and store it in the right sheath or holder.",
        "You can use a simple knife or hand tool and store it without cutting yourself.",
        ["Where should the blade point when you cut?", "What do you do with a damaged tool?"],
        ["osha-hand-tools", "nps-navigation", "extension-cooperative"],
    ),
    "survival-navigation-route": _cur(
        "Read a map, set a bearing and leave a route card.",
        "Plan a local walk on paper with checkpoints, distance and a return time.",
        "Name the items a trusted contact needs on your route card.",
        "Write and share a real route card before your next local walk.",
        "You can plan a walk so you stay found and can navigate without a phone.",
        ["What does a bearing measure?", "Why leave a route card with someone not on the trip?"],
        ["nps-navigation", "usgs-maps", "fs-lost"],
    ),
    "survival-weather-awareness": _cur(
        "Use the forecast, watch signs and set a turn-back time.",
        "Write a weather go/no-go card for one local activity.",
        "State the lightning rule and the flood rule.",
        "Plan an outing with a forecast check, a turn-back time and a shelter option.",
        "You can spot dangerous weather early and move before it arrives.",
        ["How long after the last thunder should you wait?", "What should you never walk or drive through?"],
        ["nws-safety", "nwr-weather-radio", "noaa-jetstream"],
    ),
    "survival-food-foraging-limits": _cur(
        "Pack safe food, cook it safely and leave wild food alone without expert identification.",
        "Build a 72-hour shelf-stable food list and a no-foraging rule card.",
        "Explain the biggest danger of foraging as a beginner.",
        "Make a 72-hour emergency food plan with a manual can opener and a simple cooking plan.",
        "You can feed yourself safely in an emergency without risky foraging.",
        ["What do you do if a friend eats a wild mushroom?", "What belongs in an emergency food box?"],
        ["fsis-food-safety", "cdc-food-safety", "msu-foraging"],
    ),
    "survival-hygiene-sanitation": _cur(
        "Wash hands, dispose of waste away from water and camp, and keep food safe from animals.",
        "Pack a small handwash and waste kit and measure 200 feet on a local map or yard.",
        "State the handwashing time and the cathole depth and distance rule.",
        "Set up a camp-style hygiene kit and write a waste plan for one local area.",
        "You can keep yourself and your water clean in the field with a tiny kit.",
        ["Why stay 200 feet from water?", "When should you pack out toilet paper instead of burying it?"],
        ["lnt-waste", "cdc-preparedness", "cdc-healthy-water"],
    ),
    "survival-first-aid-response": _cur(
        "Check danger, call for help, apply direct pressure and keep a person calm and warm.",
        "Write an emergency card with local numbers and the call-first steps.",
        "Say the first three actions for a bleeding injury.",
        "Make a first aid card and find the nearest certified first aid course in your area.",
        "You can act calmly in the first minutes and get the right help moving.",
        ["Why check the scene first?", "What do you tell the dispatcher?"],
        ["medlineplus-first-aid", "nhs-first-aid", "redcross-prepare"],
    ),
    "survival-vehicle-breakdown": _cur(
        "Pull off safely, stay with the vehicle when safe and call for help.",
        "Check or build a small vehicle kit and test the flashlight and charger.",
        "Name the two cold-weather engine rules and the carbon monoxide warning signs.",
        "Make a vehicle emergency card with roadside help and a cold-weather plan.",
        "You can handle a breakdown or being stuck without walking into danger.",
        ["Why clear the exhaust pipe in snow?", "When should you leave the vehicle?"],
        ["ready-car", "nws-safety", "cpsc-co"],
    ),
    "survival-kits-and-checklists": _cur(
        "Build and rotate home, vehicle and go-bag kits with printed checklists.",
        "Audit three kits, check dates and water amounts, and replace one expired item.",
        "Explain the Ready.gov water rule and the yearly kit review rule.",
        "Build or update one complete kit and print its checklist for the household.",
        "You can leave home or shelter at home with a kit that actually works.",
        ["How much water per person per day?", "How often do you review a kit?"],
        ["ready-kit", "ready-plan", "ready-car"],
    ),
    "survival-vehicle-rv-safety": _cur(
        "Prevent carbon monoxide and propane dangers and respond correctly to alarms and leaks.",
        "Test the CO alarm and write the fuel-leak steps on a card for the vehicle or RV.",
        "Explain why you must not operate a light switch when you smell propane.",
        "Do an RV or vehicle gas-safety walk-through with an adult and note one fix to make.",
        "You can recognize CO and propane danger and get everyone to safety fast.",
        ["What do you do when a CO alarm sounds?", "Why is carbon monoxide so dangerous?"],
        ["cpsc-co", "perc-propane", "usfa-prevention"],
    ),
    "survival-study-capstone": _cur(
        "Run a small realistic drill and teach one survival rule back.",
        "Run a 20-minute readiness drill with a friend and debrief one gap.",
        "Teach one rule from each level in your own words.",
        "Complete a full survival study self-test and teach a short lesson to a friend or family member.",
        "You can use the survival guide, run a drill and teach the core rules to someone else.",
        ["What is your first action in any emergency?", "What is one gap your drill found?"],
        ["ready-plan", "cdc-preparedness", "redcross-prepare"],
    ),
}


def _mc(prompt: str, options: Sequence[str], answer: str, explanation: str, hint: str, xp: int = 12) -> Dict[str, Any]:
    return {"type": "multiple_choice", "prompt": prompt, "options": list(options), "answer": answer, "explanation": explanation, "hint": hint, "xp": xp}


def _sc(prompt: str, correct: str, wrong1: str, wrong2: str, explanation: str, hint: str, xp: int = 12) -> Dict[str, Any]:
    return {"type": "scenario_choice", "prompt": prompt, "options": [correct, wrong1, wrong2], "answer": correct, "explanation": explanation, "hint": hint, "xp": xp}


def _tf(prompt: str, truth: bool, explanation: str, hint: str, xp: int = 10) -> Dict[str, Any]:
    return {"type": "true_false", "prompt": prompt, "options": ["true", "false"], "answer": "true" if truth else "false", "explanation": explanation, "hint": hint, "xp": xp}


def _fb(prompt: str, accepts: Sequence[str], explanation: str, hint: str, xp: int = 10) -> Dict[str, Any]:
    items = [str(item).lower() for item in accepts]
    return {"type": "fill_blank", "prompt": prompt, "answer": items[0], "accept": items, "explanation": explanation, "hint": hint, "xp": xp}


def _ord(prompt: str, correct: Sequence[str], explanation: str, hint: str, xp: int = 14) -> Dict[str, Any]:
    items = list(correct)
    options = list(reversed(items))
    if options == items:
        options = items[1:] + items[:1]
    return {"type": "order", "prompt": prompt, "options": options, "answer": items, "explanation": explanation, "hint": hint, "xp": xp}


def _final(prompt: str, correct: str, wrong1: str, wrong2: str, explanation: str) -> Dict[str, Any]:
    return {"type": "scenario_choice", "prompt": prompt, "options": [correct, wrong1, wrong2], "answer": correct, "explanation": explanation, "hint": "Choose the plan that lowers risk and checks the result."}


SURVIVAL_LESSONS: Dict[str, Dict[str, Any]] = {
    "survival-first-five-minutes": {
        "story": "The trail behind you looks the same in every direction. Your heart is racing and you want to walk fast. The first five minutes decide how the next hours go.",
        "hook": "When you realize you are lost, what is the very first move?",
        "objectives": [
            "Use the STOP steps: Stop, Think, Observe, Plan.",
            "Check immediate danger and keep the group together.",
            "Stay where rescuers can find you unless danger forces you to move.",
        ],
        "steps": [
            _mc("In the STOP steps for a lost person, what comes right after Stop?", ["Think about where you are and how you got there", "Walk faster to find a road", "Split the group up"], "Think about where you are and how you got there", "US Forest Service guidance says stop, stay calm, think back over your route, observe your surroundings, then plan.", "The word after Stop starts with T."),
            _tf("If you are lost, safe and have a way to signal, staying put usually helps rescuers find you sooner than walking at random.", True, "US Forest Service and National Park Service guidance says stay put unless you must move to avoid danger, because a moving target is harder to find.", "Think about how search teams cover ground."),
            _ord("Put these first-five-minutes actions in a safe order after you notice you are lost.", ["Stop and check for immediate danger", "Stay put and keep the group together", "Signal and call for help with your location"], "Stop and check danger first, then settle safely in one place, then signal and call for help.", "Calm, stay safe, then call or signal."),
            _sc("You are safe on a marked trail but do not know which way to go. What is the best first move?", "Stop, use your map or last known point, call for help if needed and stay put unless you are certain of the route", "Pick a direction and jog until something looks familiar", "Leave your pack on the trail and climb a cliff to look around", "Stopping and staying found beats random movement; only self-rescue when you are sure of the route.", "Choose the calm option that keeps you findable."),
        ],
        "order": ["Stop and check for immediate danger", "Stay put and keep the group together", "Signal and call for help with your location"],
        "final": _final("You hear a branch fall and smell smoke nearby while you are lost. What do you do first?", "Move away from the immediate danger to a safer spot, then stop, stay together and call for help", "Stay exactly where you are because you should never move", "Run downhill as fast as you can", "Staying put applies when you are safe. Move away from fire or falling limbs first, then stop and signal."),
        "principles": ["Stop, think, observe and plan before moving.", "Stay found and signal when you are safe.", "Move only to escape immediate danger."],
    },
    "survival-shelter-emergency": {
        "story": "Wind and rain arrive while you are far from shelter. You have a plastic sheet, some rope and a patch of ground. A safe shelter makes the next hours easier.",
        "hook": "What three things must a quick emergency shelter do?",
        "objectives": [
            "Pick safe ground away from falling and flooding hazards.",
            "Block wind and rain and insulate your body from the cold ground.",
            "Keep fresh air moving and never burn fuel inside a closed shelter.",
        ],
        "steps": [
            _sc("You need shelter fast. Which spot is safest?", "High, level ground away from dead trees and dry creek beds", "The bottom of a narrow gully", "Under a leaning dead tree", "High level ground avoids flash floods and falling limbs; overhead hazards are a real danger in wind.", "Pick the spot that stays dry and clear of overhead threats."),
            _mc("Why is insulation between you and the ground so important in an emergency shelter?", ["The ground pulls body heat away quickly even in mild weather", "It makes the shelter heavier", "It stops rain from falling"], "The ground pulls body heat away quickly even in mild weather", "Dry leaves, grass, cardboard or a mat slow heat loss through the ground.", "Think about conduction and cold floors."),
            _tf("A small fuel stove is safe inside a fully closed tent or snow shelter.", False, "Fuel stoves make carbon monoxide, an invisible and odorless gas that can kill. Keep combustion outside closed shelters.", "Think about invisible fumes."),
            _ord("Put these emergency shelter steps in a safe order.", ["Choose high, level ground clear of hazards", "Block wind and rain with a tarp or sheet", "Add ground insulation and keep a vent open"], "Safe location first, then weather protection, then warmth and airflow.", "Location safety comes before comfort."),
        ],
        "order": ["Choose high, level ground clear of hazards", "Block wind and rain with a tarp or sheet", "Add ground insulation and keep a vent open"],
        "final": _final("Rain is heavy and you have a tarp, rope and dry leaves. Which plan fits best?", "Set up a low wind-blocked shelter on high ground, put dry leaves between you and the ground, and leave a vent open", "Lie directly on wet soil under a dead tree", "Seal every opening tight and light a stove inside", "Safe ground, insulation and ventilation keep you warm and avoid carbon monoxide."),
        "principles": ["Choose safe ground before comfort.", "Block wind and rain and insulate from the ground.", "Never burn fuel in a closed shelter."],
    },
    "survival-water-finding": {
        "story": "A storm has knocked out the tap. You have a pot, a clean cloth, two bottles and a way to boil water. Clear water from an unknown source still needs a safe plan.",
        "hook": "What is the safest way to treat unknown clear water?",
        "objectives": [
            "Treat unknown water as unsafe until it is treated.",
            "Clear cloudy water and disinfect it with a full rolling boil.",
            "Store treated water in clean, covered, labeled containers.",
        ],
        "steps": [
            _mc("According to CDC guidance, how long should clear water boil at normal elevation for emergency disinfection?", ["A full rolling boil for 1 minute", "Warm for 10 seconds", "Until steam starts to rise"], "A full rolling boil for 1 minute", "CDC says bring clear water to a rolling boil for 1 minute; at elevations above 6,500 feet boil for 3 minutes.", "It is one minute at normal elevation."),
            _tf("Boiling water removes harmful chemicals and fuel.", False, "Boiling kills germs but does not remove harmful chemicals or fuel. If you suspect chemicals, use another source and follow local health advice.", "Think about what boiling can and cannot change."),
            _ord("Put these water safety steps in order for cloudy water.", ["Filter cloudy water through a clean cloth", "Boil the clear water for a full rolling boil", "Cool, store covered and label the container"], "Clearing particles first, then boiling, then clean storage gives safe water.", "Clear the water before you boil it."),
            _sc("You find a bottle of clear water beside an unknown tank. What is the safe assumption?", "It is unsafe until it is properly treated", "Clear water is always safe to drink", "Smell it and decide", "Germs can be in clear water. Treat unknown water before drinking it.", "Choose the cautious answer."),
        ],
        "order": ["Filter cloudy water through a clean cloth", "Boil the clear water for a full rolling boil", "Cool, store covered and label the container"],
        "final": _final("The only water nearby is cloudy and smells faintly like fuel. What is your first move?", "Do not drink it; look for another source and follow local health advice", "Boil it twice and drink it", "Run it through a clean cloth and drink it", "Boiling does not remove fuel or chemicals. Find a safer source and use official guidance."),
        "principles": ["Unknown water is unsafe until treated.", "Follow CDC and local public-health boil times.", "Keep clean containers separate and labeled."],
    },
    "survival-fire-basics": {
        "story": "The evening is cold and you have a legal fire ring, dry wood, a bucket of water and a shovel. Before any flame, the site and the rules must pass a check.",
        "hook": "What must be true before a campfire is lit?",
        "objectives": [
            "Check burn rules, wind, clearance and overhead hazards first.",
            "Keep a campfire small and never leave it unattended.",
            "Put a fire out cold with water, stirring and a touch check.",
        ],
        "steps": [
            _mc("Before lighting a campfire, which setup is safest?", ["A cleared spot at least 15 feet from tents and gear with water and a shovel nearby", "A dry grassy patch beside the tent", "Under low tree branches out of the wind"], "A cleared spot at least 15 feet from tents and gear with water and a shovel nearby", "Smokey Bear and US Forest Service guidance says keep fires away from tents, gear and low branches, clear a 10-foot area and keep water and a shovel ready.", "Choose the option with clearance and a way to put it out."),
            _tf("A campfire inside a ring of stones can be left to burn while you sleep.", False, "Never leave a campfire unattended. Embers can spread in wind and start a wildfire.", "Think about wind-blown sparks."),
            _ord("Put these campfire shutdown steps in order.", ["Drown the fire with lots of water", "Stir the ashes and add more water", "Feel with the back of your hand to check it is cold"], "Smokey Bear's method is drown, stir, drown and feel. If it is too hot to touch, it is too hot to leave.", "Water first, then stir, then check for heat."),
            _sc("The wind picks up while your small campfire is burning. What do you do?", "Stop adding wood, put the fire out completely with water and stir until cold", "Add more wood to keep it going", "Walk away and hope the wind dies down", "Wind spreads embers fast. Put the fire out fully and confirm it is cold.", "Choose the option that ends the fire now."),
        ],
        "order": ["Drown the fire with lots of water", "Stir the ashes and add more water", "Feel with the back of your hand to check it is cold"],
        "final": _final("It is a dry, windy day and there is a burn ban in the area. You are cold. What is the best choice?", "Do not light a fire; use dry layers and a safe shelter instead", "Build a very small fire in a ring of stones", "Light it and watch from the tent", "Burn bans and high wind mean no fire. Use clothing and shelter for warmth instead."),
        "principles": ["Check rules, wind and clearance before any flame.", "Keep it small, keep water and a shovel ready and never leave it.", "Drown, stir, drown and feel until the fire is cold."],
    },
    "survival-clothing-layering": {
        "story": "The forecast drops fast and the trail is wet. A heavy cotton shirt is soaked, while a wool sweater, a rain shell and dry spare socks sit in your pack.",
        "hook": "How do layers keep you warmer than one thick coat?",
        "objectives": [
            "Name the job of the base, middle and outer layers.",
            "Keep spare clothes dry and cover exposed skin.",
            "Recognize cold danger signs and warm up safely.",
        ],
        "steps": [
            _mc("Which set best matches FEMA layering guidance for cold weather?", ["A wicking base layer, an insulating middle layer and a wind-and-rain outer layer", "One soaked cotton layer next to the skin", "Only a rain coat over a bare chest"], "A wicking base layer, an insulating middle layer and a wind-and-rain outer layer", "FEMA says inner layers such as wool or synthetic move moisture, middle layers insulate and outer layers block wind and rain.", "Match each layer to its job: wick, insulate, shield."),
            _tf("Wet cotton next to the skin keeps you warm in cold wind.", False, "Cotton holds moisture and dries slowly, pulling heat from your body. Keep dry layers and change out of wet clothes.", "Think about wet fabric against skin."),
            _ord("Put these cold-weather clothing steps in order.", ["Put on a dry wicking base layer", "Add an insulating middle layer", "Add a wind and rain shell and cover exposed skin"], "Dry base first, insulation next, weather shell last, then cover head, hands and face.", "Build from the skin outward."),
            _sc("A friend starts shivering, stumbling and acting confused on a cold wet walk. What do you do first?", "Stop, get them out of the wind and wet clothes, warm them up and call for emergency help", "Tell them to jog to warm up", "Give them a drink of alcohol", "Confusion and shivering can be hypothermia, which is a medical emergency. Warm them and call for help; do not give alcohol.", "Choose the option that treats this as an emergency."),
        ],
        "order": ["Put on a dry wicking base layer", "Add an insulating middle layer", "Add a wind and rain shell and cover exposed skin"],
        "final": _final("You are caught in cold rain and your cotton shirt is soaked. What is the best plan?", "Stop somewhere dry and windy-sheltered, change into dry layers and add your shell and spare insulation", "Keep walking fast in wet cotton to stay warm", "Take off your jacket so the rain cools you evenly", "Wet clothes speed heat loss. Get out of the weather and switch to dry layers."),
        "principles": ["Wick, insulate and shield with three layers.", "Stay dry and carry spare socks, hat and gloves.", "Shivering with confusion is an emergency: warm up and get help."],
    },
    "survival-tools-knife-safety": {
        "story": "A folding knife and a small hand tool sit on the table before a camping trip. You want them to cut well, stay safe and last for years.",
        "hook": "What makes a cutting tool safer, a sharp edge or a dull one?",
        "objectives": [
            "Inspect a tool before use and keep hands behind the edge.",
            "Cut away from your body and use the right tool for the task.",
            "Close, sheath and store tools safely and follow local knife rules.",
        ],
        "steps": [
            _mc("When cutting a piece of cord in your hand, where should the blade point?", ["Away from your body and hands", "Toward your thumb", "Straight at the ground where your feet are"], "Away from your body and hands", "A sharp blade can slip; keep the edge moving away from your body and never pull it toward a hand.", "Pick the safe direction for the blade."),
            _tf("A folding knife should be closed and put away before you walk or climb.", True, "An open blade in motion can cut you badly if you trip or fall. Close and sheath it for movement.", "Think about falling with an open knife."),
            _ord("Put these knife safety steps in order.", ["Check the handle, lock and blade condition", "Cut away from your body with steady force", "Clean, dry, close and sheath the knife"], "Inspect first, cut safely, then clean and store so the edge is protected.", "Check the tool before you use it."),
            _sc("The handle on an old camping knife is cracked and loose. What do you do?", "Do not use it; retire or repair it safely before use", "Wrap tape around it once and use extra force", "Use it but keep it open in your pocket", "A loose handle can let the blade fold onto your fingers. Stop and fix or replace it.", "Choose the answer that removes the hazard."),
        ],
        "order": ["Check the handle, lock and blade condition", "Cut away from your body with steady force", "Clean, dry, close and sheath the knife"],
        "final": _final("You need to open a box and only have a sharp pocket knife. What is the safest approach?", "Check local rules and the knife lock, cut away from your body, then close and store it", "Pull the blade toward your chest for extra force", "Leave it open on the ground beside you", "A safe cut moves away from your body, and the knife closes and stores when finished."),
        "principles": ["Inspect the tool and secure the lock before use.", "Cut away from your body and keep hands clear of the edge.", "Close, sheath and store tools out of reach."],
    },
    "survival-navigation-route": {
        "story": "A friend invites you on a day walk in hills you do not know. A local map, a compass and a notebook are on the table, and the phone signal may fade.",
        "hook": "What tells a rescuer where to start looking for you?",
        "objectives": [
            "Write a route card and share it with someone staying home.",
            "Orient a map, set a bearing and check landmarks and distance.",
            "Stay found and call for help when you cannot retrace your steps.",
        ],
        "steps": [
            _mc("What should a route card left with a trusted contact include?", ["Route, start point, vehicle location and planned return time", "Only the color of your jacket", "Nothing; phones always work"], "Route, start point, vehicle location and planned return time", "NPS and US Forest Service guidance says a trip plan with route, vehicle location and return time starts a search quickly if you are overdue.", "Give the person a way to know where and when to look."),
            _tf("If you are lost and safe, retracing your steps is safe only when you are sure of where you came from; otherwise staying put helps rescuers.", True, "NPS guidance says try to find your location and retrace only if safe; if you cannot, call for help and stay findable.", "Think about certainty before moving."),
            _ord("Put these route-navigation steps in order before a walk.", ["Orient the map and mark your start point", "Set a bearing and find a landmark", "Walk, check distance and confirm the next landmark"], "Orient first, then set bearing and landmark, then walk and verify as you go.", "Align the map before setting a direction."),
            _sc("The trail splits and fog is rising on a ridge route. What is the safest choice?", "Stop, check the map, bearing and landmarks; wait or turn back if you cannot confirm your position", "Hurry downhill off the trail to find a road", "Pick a branch at random and keep moving", "In low visibility, guessing can get you hurt. Confirm position or stop and call for help.", "Choose the option that stops uncertainty."),
        ],
        "order": ["Orient the map and mark your start point", "Set a bearing and find a landmark", "Walk, check distance and confirm the next landmark"],
        "final": _final("You cannot match any landmark to the map and your phone has no signal. What should you do?", "Stay in a safe visible place, call or signal for help and wait for rescuers", "Walk in circles until you recognize a tree", "Cross a fast stream to reach a far ridge", "When you cannot confirm your position, stay visible and signal. Crossing a stream or guessing adds danger."),
        "principles": ["Share a route card before every trip.", "Orient, set a bearing and check landmarks and distance.", "If you cannot confirm your position, stop, stay visible and seek help."],
    },
    "survival-weather-awareness": {
        "story": "The morning forecast looks calm, but the sky darkens by lunch and thunder rolls somewhere beyond the ridge. The group has a turn-back time, and the storm is early.",
        "hook": "When thunder roars, where is the safest place to be?",
        "objectives": [
            "Compare the official forecast with direct sky and wind signs.",
            "Move to safety for lightning and never enter flood water.",
            "Set a turn-back time and shelter option before leaving.",
        ],
        "steps": [
            _mc("According to the National Weather Service, what is safe during a thunderstorm?", ["A substantial building or a hard-topped vehicle with windows up", "Under a tall isolated tree", "A small open picnic shelter"], "A substantial building or a hard-topped vehicle with windows up", "NWS says no place outside is safe in a thunderstorm; a substantial building or an enclosed metal-topped vehicle is the best protection.", "Pick the enclosed place, not a tree or open shelter."),
            _tf("After the last thunder, it is safe to go back outside right away when the rain stops.", False, "NWS says wait at least 30 minutes after the last sound of thunder before going back outside.", "Count 30 quiet minutes after the last thunder."),
            _ord("Put these weather safety steps in order before an outing.", ["Check the official forecast and warnings", "Pick a turn-back time and shelter option", "Watch sky and wind and move early if storms approach"], "Forecast and warnings first, then margin and shelter, then act early on what you see.", "Plan the margin before you leave."),
            _sc("The road ahead is covered by moving flood water. What do you do?", "Turn around and find a higher, safer route", "Drive through fast to keep the engine dry", "Walk across to test the depth", "Flood water can hide washed-out ground and sweep people and cars away. Never enter it.", "Choose the option that avoids flood water completely."),
        ],
        "order": ["Check the official forecast and warnings", "Pick a turn-back time and shelter option", "Watch sky and wind and move early if storms approach"],
        "final": _final("Thunder begins while you are on an open ridge with a hard-topped car a few minutes away. What do you do?", "Move quickly down to the car, get in, roll up the windows and stay until 30 minutes after the last thunder", "Stay on the ridge to watch the storm pass", "Shelter under the tallest tree nearby", "Open high ground and tall trees raise lightning risk. Use the hard-topped vehicle and wait 30 minutes after the last thunder."),
        "principles": ["Use the forecast, warnings and what you see.", "When thunder roars, go indoors and wait 30 minutes after the last thunder.", "Never walk or drive through flood water."],
    },
}

SURVIVAL_LESSONS.update({
    "survival-food-foraging-limits": {
        "story": "Day two of an outage and the pantry is thin. Someone points at a patch of wild mushrooms and says they look like the ones in a phone app. You have shelf-stable food and a camp stove.",
        "hook": "Why is wild food the wrong place to start when you are hungry?",
        "objectives": [
            "Rank food below air, shelter and water in a short emergency.",
            "Store and cook emergency food safely.",
            "Refuse wild plants and mushrooms unless a local expert identifies them.",
        ],
        "steps": [
            _mc("What is the safest rule for wild mushrooms and plants when you are not an expert?", ["Do not eat them; ask a local expert and follow official guidance", "Eat a small bite of each one first", "Trust a phone identification app"], "Do not eat them; ask a local expert and follow official guidance", "USDA FSIS and university extension services warn that poisonous look-alikes are common and that apps are not reliable enough to keep you safe.", "Choose the rule that refuses risky identification."),
            _tf("Boiling or cooking a wild mushroom always makes it safe to eat.", False, "Some toxins are not removed by cooking, and look-alikes can be deadly. Never test wild food on yourself.", "Think about toxins that survive heat."),
            _ord("Put these emergency food steps in order.", ["Use shelf-stable food you already know you can eat", "Open cans with a manual can opener and keep raw and cooked food apart", "Cook outdoors with a fuel stove and store leftovers safely"], "Safe food you know, clean handling, then safe cooking and storage.", "Start with food you already trust."),
            _sc("A friend eats a wild mushroom and feels sick an hour later. What do you do first?", "Call poison control or local emergency services and follow their instructions", "Wait a few hours and see if it passes", "Give them a large meal to dilute it", "Poisoning from wild mushrooms can be serious. Call poison control or emergency services immediately; do not wait for symptoms to worsen.", "Choose the option that gets expert medical help now."),
        ],
        "order": ["Use shelf-stable food you already know you can eat", "Open cans with a manual can opener and keep raw and cooked food apart", "Cook outdoors with a fuel stove and store leftovers safely"],
        "final": _final("You have been without power for a day and a neighbor offers wild berries picked from a roadside. What is the best response?", "Thank them but do not eat them without certain expert identification, and use your own stored food", "Eat a handful because berries are usually safe", "Feed a few to the dog first to test them", "Wild plants have toxic look-alikes and roadside plants may have chemicals. Use stored food you trust."),
        "principles": ["Food comes after air, shelter and water in a short emergency.", "Cook outdoors with a fuel stove and keep food clean.", "Never eat wild plants or mushrooms without expert identification."],
    },
    "survival-hygiene-sanitation": {
        "story": "You are camping with a small group beside a stream. Later there will be dishwashing, a bathroom plan and food storage, and the nearest clinic is far away.",
        "hook": "Where should human waste and dirty dishwater stay away from?",
        "objectives": [
            "Wash hands correctly and keep clean and dirty items apart.",
            "Site a cathole or pack-out plan away from water, camp and trails.",
            "Pack out trash and store food so animals do not come near camp.",
        ],
        "steps": [
            _mc("How long should you wash hands with soap and water?", ["At least 20 seconds", "3 seconds", "Only until they look clean"], "At least 20 seconds", "CDC says wash hands with soap and water for at least 20 seconds, or use an alcohol-based hand sanitizer when water is not available.", "Count to twenty."),
            _tf("Digging a cat hole 200 feet from water, camp and trails helps keep waste out of water sources.", True, "USDA Forest Service and Leave No Trace guidance says bury human waste 6 to 8 inches deep and at least 200 feet from water, camp and trails, and pack out trash and toilet paper when possible.", "Think about distance from streams and camps."),
            _ord("Put these camp hygiene steps in order.", ["Choose a waste spot 200 feet from water, camp and trails", "Dig a 6 to 8 inch hole and bury waste", "Cover the hole, pack out trash and wash hands"], "Far from water, buried properly, then clean hands and trash packed out.", "Pick the spot before you dig."),
            _sc("You need to wash dishes beside a lake. What is the best plan?", "Take water 200 feet away from the lake, wash with a small amount of soap, strain and scatter the water", "Wash dishes directly in the lake with soap", "Pour dirty dishwater into the stream", "Washing away from water keeps soap and food scraps out of the lake. Pack out scraps when possible.", "Choose the option that moves the wash water away from the lake."),
        ],
        "order": ["Choose a waste spot 200 feet from water, camp and trails", "Dig a 6 to 8 inch hole and bury waste", "Cover the hole, pack out trash and wash hands"],
        "final": _final("Camp is small, the stream is close and you need a bathroom plan. What is the best choice?", "Use a toilet if nearby; otherwise pack out waste or dig a cat hole 200 feet from water, camp and trails and pack out trash", "Dig a hole near the stream so it is convenient", "Leave trash and toilet paper in a pile far from camp", "Distance from water, proper burial or pack-out, and packing out trash prevent pollution and illness."),
        "principles": ["Wash hands for at least 20 seconds.", "Keep waste and dishwater at least 200 feet from water, camp and trails.", "Pack out trash and store food away from animals."],
    },
    "survival-first-aid-response": {
        "story": "Someone trips on a rocky path and cuts their forearm. Blood is soaking through a sleeve, and two people stand nearby looking at you for what to do next.",
        "hook": "What three actions come first in a real bleeding injury?",
        "objectives": [
            "Check danger, call for help and use firm direct pressure on serious bleeding.",
            "Use a barrier and keep a hurt person calm and warm.",
            "Follow dispatcher instructions and know the limits of beginner care.",
        ],
        "steps": [
            _sc("You find someone with blood soaking through a sleeve. What comes first?", "Check the scene is safe, call emergency services and press firmly on the wound with a barrier", "Give them food and ask them to walk it off", "Wash the wound with stream water before anything else", "Scene safety, calling for help and firm direct pressure come first. Do not use stream water on a deep wound.", "Pick the action that protects you and gets expert help."),
            _fb("Complete the sentence: press firmly on a bleeding wound with a clean cloth and your hand. This is called direct ____.", ["pressure", "pressing"], "Direct pressure is the basic first step to slow serious bleeding while help is on the way.", "It is a steady push with your hand."),
            _tf("If someone is not responding normally or has trouble breathing, wait and see if they feel better before calling for help.", False, "Trouble breathing or reduced responsiveness is an emergency. Call emergency services at once and follow their instructions.", "Breathing and responsiveness are urgent."),
            _ord("Put these first aid response steps in order.", ["Make sure the scene is safe for you", "Call local emergency services and follow dispatcher instructions", "Apply direct pressure and keep the person calm and warm"], "Safe scene, call and dispatcher guidance, then basic care until help arrives.", "Your safety comes before helping."),
        ],
        "order": ["Make sure the scene is safe for you", "Call local emergency services and follow dispatcher instructions", "Apply direct pressure and keep the person calm and warm"],
        "final": _final("A friend has a small cut that stops bleeding with pressure. What is a reasonable next step?", "Clean and cover it if you can, watch for problems and seek medical advice if needed", "Send them running to test it", "Ignore it because the bleeding slowed", "Even small wounds need cleaning and watching, and medical advice is wise if anything changes."),
        "principles": ["Safe scene, call for help, then basic care.", "Use firm direct pressure with a barrier on serious bleeding.", "Keep the person calm and warm and follow the dispatcher."],
    },
    "survival-vehicle-breakdown": {
        "story": "The car dies on a snowy shoulder as light fades. Traffic passes close by, the heater is cooling down and you have a blanket, a flashlight and a phone with weak signal.",
        "hook": "When is staying in the vehicle safer than walking for help?",
        "objectives": [
            "Pull off safely, use hazard lights and call for help.",
            "Stay with the vehicle when safe, especially in snow or extreme weather.",
            "Run the engine safely in short bursts and prevent carbon monoxide poisoning.",
        ],
        "steps": [
            _sc("Your car breaks down on a remote snowy road and you cannot see any building. What should you do?", "Stay in the vehicle, turn on hazards, call for help and keep the exhaust pipe clear of snow", "Walk down the road to look for a gas station", "Get out and sit on the roadside to watch for help", "NWS and Ready.gov say stay in the vehicle when stranded in snow unless you can see a safe building close by. Walking in wind-driven snow causes disorientation and cold quickly.", "Pick the option that stays sheltered and findable."),
            _mc("If you run the car engine for warmth in a snowstorm, which rule helps prevent carbon monoxide poisoning?", ["Run it only in short bursts, open a window a little and keep the exhaust pipe clear of snow", "Run it all night with the windows shut tight", "Sit outside the car beside the tailpipe"], "Run it only in short bursts, open a window a little and keep the exhaust pipe clear of snow", "NWS says run the motor about 10 minutes per hour, crack a window and clear the exhaust pipe. Carbon monoxide is invisible and odorless.", "Think about fresh air and a clear exhaust."),
            _ord("Put these breakdown safety steps in order.", ["Move off the road if safe and turn on hazard lights", "Call for help and share your location", "Settle in safely with layers, blankets and a clear exhaust"], "Get safe and visible first, then call for help, then shelter in place.", "Make your position safe before anything else."),
            _tf("It is safe to leave your vehicle and walk along a highway to get signal.", False, "Walking beside traffic is dangerous. Call from the vehicle or a safe spot off the road, and stay with the vehicle when weather limits visibility.", "Think about traffic and cold."),
        ],
        "order": ["Move off the road if safe and turn on hazard lights", "Call for help and share your location", "Settle in safely with layers, blankets and a clear exhaust"],
        "final": _final("You are stuck in traffic during a blizzard with a full tank and a blanket. What is the best plan?", "Stay belted in the vehicle, run the engine briefly each hour with a window cracked and the exhaust clear, and call for help", "Leave the car and walk toward the next town", "Keep the engine running all night with the windows shut tight", "Short engine bursts, fresh air and a clear exhaust keep you warm and avoid carbon monoxide. Stay with the vehicle when it is safe."),
        "principles": ["Get off the road, turn on hazards and call for help.", "Stay with the vehicle when it is safe, especially in extreme weather.", "Run the engine only in short bursts with fresh air and a clear exhaust."],
    },
    "survival-kits-and-checklists": {
        "story": "A power cut is likely tonight. You have a kitchen, a car in the driveway and a backpack by the door, and you want all three ready without spending a lot.",
        "hook": "What one item matters most in every kit?",
        "objectives": [
            "Build home, vehicle and go-bag kits from Ready.gov lists.",
            "Store enough water and rotate food and supplies.",
            "Use a printed checklist and review kits at least once a year.",
        ],
        "steps": [
            _mc("How much water does Ready.gov advise storing per person per day for an emergency kit?", ["At least one gallon per person per day for several days", "One cup per person per day", "A single bottle per household"], "At least one gallon per person per day for several days", "Ready.gov says store at least one gallon of water per person per day for several days, for drinking and sanitation.", "Think about one gallon per person, per day."),
            _tf("An emergency kit should be reviewed and updated at least once a year, with expired items replaced.", True, "Ready.gov says rethink your needs every year, replace expired items and keep food in a cool, dry place.", "Think about dates on food and medicine."),
            _ord("Put these kit tasks in order.", ["List your household needs and choose kit containers", "Assemble water, food, first aid, light, radio and documents", "Print a checklist, store the kit and set a yearly review date"], "Needs first, then supplies, then a checklist and a review date so the kit stays ready.", "Plan needs before packing."),
            _sc("You find a swollen, dented can in the emergency food box. What do you do?", "Discard it and replace it with a safe can", "Put it at the front to use first", "Open it and smell it to decide", "Ready.gov says throw out cans that are swollen, dented or corroded. Replace them with safe food.", "Choose the option that removes the bad can."),
        ],
        "order": ["List your household needs and choose kit containers", "Assemble water, food, first aid, light, radio and documents", "Print a checklist, store the kit and set a yearly review date"],
        "final": _final("A storm may cut power for several days and you have one evening to prepare. What is the best plan?", "Fill water containers, check food, lights, radio and medicines, and print one checklist for home, car and go-bag", "Buy one flashlight and assume water and food are fine", "Pack only a phone charger and snacks", "Water, food, light, radio, first aid and medicines across home, vehicle and go-bag cover the likely outage, and a checklist keeps it ready."),
        "principles": ["Store at least one gallon of water per person per day for several days.", "Keep kits at home, in the vehicle and ready to carry.", "Review kits at least once a year and replace expired items."],
    },
    "survival-vehicle-rv-safety": {
        "story": "A campervan with a propane stove and heater sits at a campsite. The night is cold, and someone suggests running the heater all night with the windows shut to keep warm.",
        "hook": "What gas has no smell and no color but can kill in a closed vehicle?",
        "objectives": [
            "Prevent carbon monoxide poisoning in vehicles and RVs.",
            "Recognize a propane leak and act without making sparks.",
            "Respond correctly to a CO alarm or gas smell.",
        ],
        "steps": [
            _mc("Which rule keeps an RV or vehicle safe from carbon monoxide?", ["Never run a generator, charcoal grill or unvented fuel heater inside; keep vents clear and install a CO alarm", "Crack a window and run the generator inside", "Cook with a charcoal grill in the aisle"], "Never run a generator, charcoal grill or unvented fuel heater inside; keep vents clear and install a CO alarm", "CPSC and USFA say carbon monoxide is invisible and odorless. Never run generators, grills or unvented fuel heaters in enclosed spaces.", "Choose the option with no fuel burning inside."),
            _tf("When a carbon monoxide alarm sounds in an RV, you should open windows and look for the leak before getting everyone outside.", False, "CPSC says never try to find the source of the CO. Immediately move everyone outside to fresh air and call emergency services; do not re-enter until responders give permission.", "Get out first, then call."),
            _ord("Put these propane leak steps in order.", ["Avoid flames, sparks, switches and phones", "Get everyone out of the area", "Call the propane supplier or your local emergency number (911 in the U.S.) from a safe distance"], "No sparks, get out, then call from safety. Shut the tank valve only if it is safe to do so.", "Leave first, then call for help."),
            _sc("You smell rotten-egg gas inside an RV. What is the safest first move?", "Do not touch switches or phones; get everyone outside, then call the propane supplier or your local emergency number (911 in the U.S.) from a safe distance", "Turn on the light to look for the leak", "Call the propane company from the stove", "The first move is to get everyone out without creating a spark, then call for help from a safe distance.", "Choose the option that avoids sparks and gets everyone out."),
        ],
        "order": ["Avoid flames, sparks, switches and phones", "Get everyone out of the area", "Call the propane supplier or your local emergency number (911 in the U.S.) from a safe distance"],
        "final": _final("The CO alarm wakes you in the campervan at night. What do you do first?", "Get everyone outside into fresh air, call emergency services and do not re-enter until responders say it is safe", "Open the vents and search for the leak", "Unplug the alarm and go back to sleep", "CPSC says treat a CO alarm as a deadly warning: get outside to fresh air, call for help and stay out until told it is safe."),
        "principles": ["Never burn fuel in a closed vehicle or RV.", "A CO alarm means get outside to fresh air and call for help.", "A propane smell means no sparks, get out, then call from a safe distance."],
    },
    "survival-study-capstone": {
        "story": "You have studied the Survival ladder from first priorities to vehicle and RV safety. Now a friend asks you to prove it with one calm, safe drill and a short teach-back.",
        "hook": "What proves you know a survival rule: reading it or using and teaching it?",
        "objectives": [
            "Review the core survival priorities and the rule of threes.",
            "Run a short readiness drill and debrief one gap.",
            "Teach one survival rule back in plain words.",
        ],
        "steps": [
            _mc("Which order is the rule-of-threes memory aid meant to teach?", ["Air and severe bleeding, then shelter and body heat, then water, then food", "Food first, then water, then shelter", "Shelter and water are never urgent"], "Air and severe bleeding, then shelter and body heat, then water, then food", "The rule of threes (Oregon State Emergency Management adds 3 seconds without blood and 3 minutes without air) is a memory aid for priorities, not a countdown clock.", "Pick the order that saves life first."),
            _tf("A safe drill should be daylight, supervised and in a known area, and stop at once for real danger or injury.", True, "Practice exists to build skill, not risk. Good light, known ground, supervision and a phone with signal keep it safe.", "Think about what keeps practice safe."),
            _ord("Put these capstone drill steps in order.", ["Pick one safe scenario and brief the group", "Use your kit and practice the first actions", "Debrief, note one gap and plan one fix"], "Brief, practice, then debrief and fix one gap before the next drill.", "Start with clear limits."),
            _sc("During a home readiness drill you find the emergency light has dead batteries. What is the best next step?", "Replace the batteries, write the date on your checklist and set a review reminder", "Ignore it because the drill is over", "Move the light to another room", "A drill is meant to find gaps. Fix the gap and record the review date so the kit works next time.", "Choose the option that fixes the gap."),
        ],
        "order": ["Pick one safe scenario and brief the group", "Use your kit and practice the first actions", "Debrief, note one gap and plan one fix"],
        "final": _final("You want to prove your survival readiness to a friend. What is the best plan?", "Run a short supervised daylight drill, show your kit and teach one rule back in plain words", "Skip practice and read the guide aloud", "Hide in a forest alone to make it realistic", "Readiness is shown by safe practice and clear teaching, not by risky stunts."),
        "principles": ["Priorities first: air, bleeding, shelter, water, food.", "Run drills in daylight, supervised and safe.", "Debrief, fix one gap and teach one rule."],
    },
})

SURVIVAL_FIELD_TASKS: Dict[str, Dict[str, Any]] = {
    "survival-first-five-minutes": {
        "title": "Make a first-five-minutes card",
        "steps": [
            "Write STOP and the three first actions: check danger, stay put if safe, call for help.",
            "Practice three short whistle blasts, pause and listen, then repeat.",
            "Share the card and your planned route with someone before your next outing.",
        ],
        "tools": ["Index card", "Pencil", "Whistle (or a loud voice)"],
    },
    "survival-shelter-emergency": {
        "title": "Build a low tarp shelter test",
        "steps": [
            "Pick a safe level spot clear of dead limbs and low ground.",
            "Drape a tarp or plastic sheet low to block wind and rain, tied to safe anchors.",
            "Put dry leaves, cardboard or a mat under you and leave one vent open.",
        ],
        "tools": ["Tarp or plastic sheet", "Rope or cord", "Dry leaves or mat"],
    },
    "survival-water-finding": {
        "title": "Clear, boil and label a water test",
        "steps": [
            "Pour cloudy water through a clean cloth into a clean pot.",
            "Bring clear water to a full rolling boil for 1 minute (3 minutes above 6,500 feet).",
            "Let it cool, pour it into a clean covered bottle and write the date on a label.",
        ],
        "tools": ["Pot with lid", "Clean cloth", "Clean bottle and label", "Stove or hot plate"],
    },
    "survival-fire-basics": {
        "title": "Measure a safe campfire site and write the shutdown card",
        "steps": [
            "Check local burn rules and pick a cleared spot at least 15 feet from tents and gear.",
            "Mark a 10-foot cleared area and confirm water and a shovel are ready.",
            "Write the shutdown steps: drown, stir, drown, feel with the back of your hand.",
        ],
        "tools": ["Tape measure or paced steps", "Paper", "Pencil", "Bucket and shovel (for a real site)"],
    },
    "survival-clothing-layering": {
        "title": "Pack a three-layer test kit",
        "steps": [
            "Choose a wicking base layer, insulating middle layer and weather shell from your clothes.",
            "Put a few drops of water on the outer layer and check that it beads instead of soaking in.",
            "Add spare dry socks, hat and gloves to a small bag and label it for cold outings.",
        ],
        "tools": ["Wool or synthetic base layer", "Fleece or sweater", "Rain shell", "Spare dry socks and hat"],
    },
    "survival-tools-knife-safety": {
        "title": "Knife and hand tool safety check",
        "steps": [
            "Check the handle, lock and blade for cracks, rust or looseness.",
            "Following local rules, cut a piece of paper away from your body with steady force.",
            "Clean and dry the tool, close it and store it in its sheath or holder.",
        ],
        "tools": ["Folding knife or hand tool", "Scrap paper or cardboard", "Cloth", "Sheath or holder"],
    },
    "survival-navigation-route": {
        "title": "Write a local route card",
        "steps": [
            "Mark your start point, route and landmarks on a local paper map.",
            "Measure one bearing and distance, and write a planned return time.",
            "Leave the route card with someone who is not on the walk.",
        ],
        "tools": ["Local paper map", "Compass", "Notebook and pencil"],
    },
    "survival-weather-awareness": {
        "title": "Make a weather go/no-go card",
        "steps": [
            "Write the official forecast, any warnings and a turn-back time.",
            "List the lightning rule and the flood rule on the card.",
            "Pick a safe shelter option on your route and share the card with a friend.",
        ],
        "tools": ["Notebook", "Weather radio or printed forecast", "Local map"],
    },
    "survival-food-foraging-limits": {
        "title": "Build a 72-hour food box",
        "steps": [
            "List and pack shelf-stable foods your household already eats.",
            "Add a manual can opener, water and a small outdoor stove or ready-to-eat meals.",
            "Write a no-foraging card: no wild plants or mushrooms without a local expert.",
        ],
        "tools": ["Box or bin", "Canned or dry food", "Manual can opener", "Notebook"],
    },
    "survival-hygiene-sanitation": {
        "title": "Set up a field hygiene and waste kit",
        "steps": [
            "Pack soap or hand sanitizer, toilet paper, a trowel and sealable waste bags.",
            "Measure 200 feet (about 70 adult paces) from a water source on a map or yard.",
            "Write your waste plan: use facilities first, cat hole 6 to 8 inches deep if allowed, pack out trash.",
        ],
        "tools": ["Soap or sanitizer", "Trowel or scoop", "Sealable bags", "Tape measure or pacing"],
    },
    "survival-first-aid-response": {
        "title": "Make a first aid response card",
        "steps": [
            "Write local emergency numbers and a calm call script.",
            "List the first steps: check danger, call, direct pressure, keep calm and warm.",
            "Find one certified local first aid course and write down how to sign up.",
        ],
        "tools": ["Index card", "Pencil", "Phone contact list"],
    },
    "survival-vehicle-breakdown": {
        "title": "Check or build a vehicle emergency kit",
        "steps": [
            "Check for water, snacks, blanket, warm clothes, flashlight, charger and reflective triangle.",
            "Test the flashlight and phone charger and replace dead batteries.",
            "Write a stay-safe card: pull off, hazards on, call for help, clear the exhaust in snow.",
        ],
        "tools": ["Blanket", "Water and snacks", "Flashlight", "Reflective triangle or vest"],
    },
    "survival-kits-and-checklists": {
        "title": "Audit home, vehicle and go-bag kits",
        "steps": [
            "List what you already have in each kit and mark missing items.",
            "Check water amounts (one gallon per person per day for several days), food dates and medicines.",
            "Replace one expired item, print one checklist for each kit and set a yearly review date.",
        ],
        "tools": ["Notebook", "Printed Ready.gov checklist", "Marker", "Storage bins or bags"],
    },
    "survival-vehicle-rv-safety": {
        "title": "Write a vehicle and RV fuel safety card",
        "steps": [
            "Find the CO alarm and test its test button, or add one for the vehicle or RV.",
            "Write the CO alarm steps: get outside to fresh air, call help, do not re-enter until told.",
            "Write the propane leak steps: no sparks or switches, get everyone out, call from a safe distance.",
        ],
        "tools": ["Index card", "Pencil", "CO alarm (if present)"],
    },
    "survival-study-capstone": {
        "title": "Run a 20-minute readiness drill",
        "steps": [
            "Pick one safe scenario, such as a power cut or a lost-person tabletop drill in a known area.",
            "Use your kit and practice the first actions: stop, check danger, shelter, call and check in.",
            "Debrief for five minutes, write one gap and set a date to fix it.",
        ],
        "tools": ["Your emergency kit", "Notebook", "Phone or whistle", "Timer"],
    },
}

EXTRA_GLOSSARY: List[Dict[str, str]] = [
    {"term": "rule of threes", "definition": "A memory aid for survival priorities: air and severe bleeding first, then shelter and body heat, then water, then food. The numbers are rough guideposts, not a countdown clock."},
    {"term": "STOP", "definition": "Stop, Think, Observe, Plan: a calm first routine to use when you realize you are lost or in trouble."},
    {"term": "hypothermia", "definition": "A dangerous drop in body temperature from cold, wind or wet clothes. Shivering, confusion, fumbling hands and drowsiness are warning signs; call emergency services."},
    {"term": "heat stroke", "definition": "A life-threatening overheating emergency with confusion or unconsciousness. Call emergency services and cool the person right away."},
    {"term": "layering", "definition": "Dressing in a wicking base layer, an insulating middle layer and a weather-blocking outer layer to stay warm and dry."},
    {"term": "cathole", "definition": "A small hole 6 to 8 inches deep and at least 200 feet from water, camp and trails, used to bury human waste where local rules allow it."},
    {"term": "turn-back time", "definition": "A planned time to stop and head back so you reach safety before dark or bad weather."},
    {"term": "route card", "definition": "A written trip plan with your route, start point, vehicle location and return time, left with a trusted contact."},
    {"term": "campfire", "definition": "A small outdoor fire in a cleared, legal site that is watched until it is out cold."},
    {"term": "sheath", "definition": "A cover that holds and protects a knife blade when the knife is not in use."},
    {"term": "wild food", "definition": "Plants, berries or mushrooms growing freely outdoors. Do not eat them unless a local expert identifies them."},
    {"term": "go-bag", "definition": "A small packed bag of emergency supplies you can grab and carry when you must leave quickly."},
    {"term": "vehicle emergency kit", "definition": "Supplies kept in a vehicle, such as a blanket, water, snacks, flashlight, phone charger and reflective triangle."},
    {"term": "first aid kit", "definition": "A stocked pouch of gloves, dressings, clean cloths and basic supplies for small injuries, kept where you can find it."},
    {"term": "carbon monoxide alarm", "definition": "A device that sounds when carbon monoxide gas is present. Get outside to fresh air, call emergency services and do not re-enter until responders say it is safe."},
    {"term": "propane leak", "definition": "Escaping propane gas, often marked by a rotten-egg odor. Avoid sparks or switches, get everyone out and call from a safe distance."},
    {"term": "rolling boil", "definition": "Water boiling hard with bubbles that cannot be stirred down. CDC says boil clear water for 1 minute, or 3 minutes above 6,500 feet."},
    {"term": "ground insulation", "definition": "A dry layer such as leaves, cardboard or a mat placed between your body and the ground to slow heat loss."},
    {"term": "flood water", "definition": "Water covering land or roads after heavy rain or a flood. Never walk or drive through it."},
]

EXTRA_TOPIC_GLOSSARY: Dict[str, List[str]] = {
    "survival-first-five-minutes": ["STOP", "rule of threes", "signal"],
    "survival-shelter-emergency": ["shelter", "ground insulation", "ventilation", "carbon monoxide"],
    "survival-water-finding": ["filtration", "disinfection", "rolling boil", "contamination"],
    "survival-fire-basics": ["campfire", "clearance", "fire extinguisher"],
    "survival-clothing-layering": ["layering", "hypothermia", "ground insulation"],
    "survival-tools-knife-safety": ["personal protective equipment (PPE)", "guarding", "sheath"],
    "survival-navigation-route": ["route card", "compass bearing", "topographic map", "turn-back time"],
    "survival-weather-awareness": ["forecast", "turn-back time", "flood water"],
    "survival-food-foraging-limits": ["wild food", "contamination", "sanitation"],
    "survival-hygiene-sanitation": ["cathole", "sanitation", "contamination"],
    "survival-first-aid-response": ["direct pressure", "emergency number", "first aid kit"],
    "survival-vehicle-breakdown": ["vehicle emergency kit", "carbon monoxide", "hypothermia"],
    "survival-kits-and-checklists": ["go-bag", "emergency plan", "clean water", "vehicle emergency kit"],
    "survival-vehicle-rv-safety": ["carbon monoxide alarm", "propane leak", "carbon monoxide"],
    "survival-study-capstone": ["rule of threes", "emergency plan", "emergency number"],
}

SOURCE_TOPIC_ADDITIONS: Dict[str, List[str]] = {
    "osu-rule-of-threes": ["survival-priorities", "survival-first-five-minutes", "survival-study-capstone"],
    "usaf-rule-of-threes": ["survival-first-five-minutes"],
    "fs-lost": ["survival-first-five-minutes", "survival-navigation-route", "survival-signaling"],
    "smokey-campfire": ["survival-fire-basics"],
    "fema-winter": ["survival-clothing-layering", "survival-exposure-protection", "survival-vehicle-breakdown"],
    "lnt-waste": ["survival-hygiene-sanitation"],
    "perc-propane": ["survival-vehicle-rv-safety"],
    "msu-foraging": ["survival-food-foraging-limits"],
    "ready-car": ["survival-vehicle-breakdown", "survival-kits-and-checklists"],
    "ready-plan": ["survival-first-five-minutes", "survival-kits-and-checklists", "survival-study-capstone"],
    "nps-navigation": ["survival-first-five-minutes", "survival-navigation-route", "survival-tools-knife-safety"],
    "ready-shelter": ["survival-shelter-emergency", "survival-clothing-layering"],
    "nws-safety": ["survival-shelter-emergency", "survival-clothing-layering", "survival-weather-awareness", "survival-vehicle-breakdown"],
    "cpsc-co": ["survival-shelter-emergency", "survival-vehicle-rv-safety", "survival-vehicle-breakdown"],
    "cdc-healthy-water": ["survival-water-finding", "survival-hygiene-sanitation"],
    "who-water": ["survival-water-finding"],
    "ready-kit": ["survival-water-finding", "survival-kits-and-checklists"],
    "usfa-prevention": ["survival-fire-basics", "survival-vehicle-rv-safety"],
    "nfpa-home": ["survival-fire-basics"],
    "osha-hand-tools": ["survival-tools-knife-safety"],
    "extension-cooperative": ["survival-tools-knife-safety"],
    "usgs-maps": ["survival-navigation-route"],
    "nwr-weather-radio": ["survival-weather-awareness"],
    "noaa-jetstream": ["survival-weather-awareness"],
    "fsis-food-safety": ["survival-food-foraging-limits"],
    "cdc-food-safety": ["survival-food-foraging-limits"],
    "cdc-preparedness": ["survival-hygiene-sanitation", "survival-study-capstone"],
    "medlineplus-first-aid": ["survival-first-aid-response"],
    "nhs-first-aid": ["survival-first-aid-response"],
    "redcross-prepare": ["survival-first-aid-response", "survival-study-capstone"],
}

# Aliases so ``learning_curriculum`` can collect this module like the other batches.
EXTRA_TOPICS = SURVIVAL_TOPICS
EXTRA_LESSONS = SURVIVAL_LESSONS
EXTRA_FIELD_TASKS = SURVIVAL_FIELD_TASKS
EXTRA_CURRICULUM = SURVIVAL_CURRICULUM
