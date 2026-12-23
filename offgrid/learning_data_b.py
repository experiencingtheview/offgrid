"""Learning Center content batch B: repair, planning, shelter and fire."""

from __future__ import annotations

from typing import Any, Dict, List, Sequence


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


def _topic(topic_id: str, domain: str, title: str, summary: str, why: str, risk: str, essential: int, keywords: Sequence[str], safety: Sequence[str], prerequisites: Sequence[str], minutes: int = 12) -> Dict[str, Any]:
    return {
        "id": topic_id,
        "domain": domain,
        "title": title,
        "summary": summary,
        "why": why,
        "risk": risk,
        "essential": int(essential),
        "keywords": list(keywords),
        "safety": list(safety),
        "prerequisites": list(prerequisites),
        "estimated_minutes": int(minutes),
        "custom": False,
    }


EXTRA_TOPICS: List[Dict[str, Any]] = [
    _topic(
        "repair-troubleshooting", "repair", "Troubleshoot one fault at a time",
        "Describe the fault, list likely causes, test one thing and write down what changed.",
        "A calm fault-finding habit saves parts and prevents guessing.",
        "medium", 4, ["symptom", "cause", "test", "record", "unplug"],
        ["Unplug or switch off the item and let it cool before touching it. Do not open mains wiring or sealed pressure parts; stop and call a qualified person for those."],
        ["repair-decision"],
    ),
    _topic(
        "repair-parts-manuals", "repair", "Parts, manuals and safe substitutes",
        "Use the maker's manual, match exact part numbers and choose safe substitutes only when they meet the same limits.",
        "The right part and the right manual prevent repeat failures and unsafe fixes.",
        "medium", 3, ["manual", "part-number", "rating", "substitute", "match"],
        ["Use only parts rated for the same voltage, load and material. Do not substitute parts in mains, gas or pressure equipment; ask a qualified person.", "Stop and get help from a qualified professional or local emergency service if anything is outside this lesson's safe beginner scope."],
        ["repair-troubleshooting"],
    ),
    _topic(
        "repair-maintenance-log", "repair", "Preventive maintenance log",
        "List household items, set simple check dates, record repairs and retire items that keep failing.",
        "Small regular checks prevent surprise breakdowns and show when replacement is smarter.",
        "medium", 3, ["schedule", "log", "inspect", "retire", "record"],
        ["Keep logs away from water and heat. Stop and get qualified help for gas, mains, brake or pressure equipment; do not treat a log as permission to open sealed parts."],
        ["repair-parts-manuals"],
    ),
    _topic(
        "planning-emergency-kit", "planning", "Build and rotate an emergency kit",
        "Choose supplies for your household, store safe water and food, and refresh the kit on a set date.",
        "A small kit you have checked works better than a big pile you forgot about.",
        "low", 4, ["water", "food", "kit", "rotate", "review"],
        ["Follow local health advice for water treatment and medicine storage. Check expiry dates and replace expired items; never use swollen, dented or leaking cans."],
        ["planning-emergency"],
    ),
    _topic(
        "planning-communication-drills", "planning", "Contact plan and practice drills",
        "Write contacts and meeting places, choose an out-of-area contact and practice the plan twice a year.",
        "People act faster when they have already practiced where to go and whom to call.",
        "low", 4, ["contact", "meeting-place", "drill", "check-in", "practice"],
        ["Follow official instructions during a real emergency. Never enter a hazard to reach a meeting point; stay put and call emergency services if someone is injured."],
        ["planning-emergency-kit"],
    ),
    _topic(
        "planning-continuity-review", "planning", "Two-week continuity and review",
        "Plan water, food, power, medicine and money for two weeks, then review the gaps with your household.",
        "Two weeks of thought turns a short outage from a crisis into a calm routine.",
        "low", 3, ["two-week", "review", "gap", "power", "household"],
        ["Store fuel outdoors and run fuel generators outside; follow local rules for storage and official advice for power cuts and evacuations."],
        ["planning-communication-drills"],
    ),
    _topic(
        "shelter-heating-carbon-monoxide", "shelter", "Safe heat and carbon monoxide",
        "Use safe heating, keep combustion outdoors and know the signs that need fresh air and emergency help.",
        "Carbon monoxide is invisible and can kill in a closed room, so safe habits come first.",
        "high", 5, ["heat", "carbon-monoxide", "vent", "alarm", "outdoors"],
        [
            "Run generators, charcoal grills and fuel-burning heaters outdoors only, away from doors, windows and vents; never use them in a home, garage, basement, tent or other enclosed space.",
            "Carbon monoxide is invisible and odorless. If an alarm sounds or someone has headache, dizziness, nausea or confusion, move everyone to fresh air and call emergency services; do not re-enter until responders say it is safe.",
            "Stop and call a qualified technician or emergency services for any heating fault, gas smell or alarm you cannot explain.",
        ],
        ["survival-shelter"],
    ),
    _topic(
        "shelter-indoor-emergency", "shelter", "Shelter in place or evacuate",
        "Compare official instructions, know how to close a room safely and leave by the safest route when told.",
        "The right choice depends on the emergency and what officials tell you to do.",
        "medium", 4, ["officials", "seal", "room", "evacuate", "route"],
        [
            "Follow local officials for shelter-in-place versus evacuation; do not guess when a warning is active.",
            "If you must leave, take your kit, avoid flood water and smoke, and call emergency services if anyone is in danger.",
            "Stop and ask local services for help when you cannot shelter safely or when someone needs medical help.",
        ],
        ["shelter-heating-carbon-monoxide"],
    ),
    _topic(
        "shelter-weatherproofing", "shelter", "Low-cost weatherproofing",
        "Stop drafts, keep heat in and keep moisture out with simple, reversible steps that need no roof work.",
        "Small low-cost fixes make a room warmer, drier and cheaper to heat.",
        "medium", 3, ["draft", "insulate", "moisture", "door", "window"],
        [
            "Keep vents and heating appliance air intakes clear; never block a flue or ventilation opening.",
            "Do not climb roofs or ladders for repairs. Stop and call a qualified person for roof, gas, electrical or structural work.",
            "Follow the maker's instructions for any seal, film or insulation product and keep it away from flames and hot surfaces.",
        ],
        ["shelter-indoor-emergency"],
    ),
    _topic(
        "fire-cooking-safety", "fire", "Safe cooking fire and stove habits",
        "Set up a stove or cooking fire with clearance, wind protection and a person watching until it is cold.",
        "Most cooking fires start from a rushed setup and an unwatched pan or flame.",
        "high", 5, ["clearance", "wind", "watch", "extinguish", "stove"],
        [
            "Never leave cooking unattended; keep pot handles turned in and flammable items away from the stove.",
            "Use fuel-burning stoves and grills outdoors only, away from doors, windows and tents. Never use them inside an enclosed space.",
            "If a fire grows beyond a small pan fire or spreads, get out, stay out and call the fire department. Stop and get help rather than fighting a larger fire yourself.",
        ],
        ["fire-safety"],
    ),
    _topic(
        "fire-smoke-alarms-extinguishers", "fire", "Smoke alarms and extinguisher limits",
        "Test smoke alarms each month, replace them on schedule and know when to leave instead of fighting a fire.",
        "Working alarms give time to escape; an extinguisher is only for a small fire with a clear exit.",
        "high", 5, ["alarm", "test", "battery", "extinguisher", "exit"],
        [
            "Install smoke alarms in every bedroom, outside each sleeping area and on every level; test them monthly with the test button and replace them 10 years from the manufacture date (USFA).",
            "If the alarm sounds or a fire is not tiny, get outside, stay outside and call the fire department from outside. Never go back inside.",
            "Only use an extinguisher on a small fire if you are trained, have a clear exit and the fire department has been called; otherwise leave. Stop and call emergency services for any fire, smoke or alarm you cannot explain.",
        ],
        ["fire-cooking-safety"],
    ),
    _topic(
        "fire-wildfire-preparedness", "fire", "Wildfire readiness around the home",
        "Clear dry fuels near the home, plan an evacuation route and leave early when officials warn.",
        "Dry grass, leaves and stored fuel near a building can carry a small spark into a home fire.",
        "high", 5, ["dry-fuel", "evacuate", "route", "warning", "clearance"],
        [
            "Follow local fire bans and official evacuation orders; leave early when told and take your kit.",
            "Keep dry grass, leaves, propane cylinders and firewood away from walls and vents; do not use tools that throw sparks on dry days.",
            "Do not fight a wildfire yourself and do not climb roofs. Call emergency services, move to safety and get qualified help for any fire work.",
        ],
        ["fire-smoke-alarms-extinguishers"],
    ),
]


EXTRA_CURRICULUM: Dict[str, Dict[str, Any]] = {
    "repair-troubleshooting": {
        "level_goal": "Find a likely cause by testing one thing at a time and logging results.",
        "practice": "Pick one small unplugged item that misbehaves and write a five-line fault sheet.",
        "check": "Name the symptom, one likely cause and one safe test you can do without mains power.",
        "project": "Troubleshoot one household item end to end and write a repair-or-stop note.",
        "payoff": "You can find the cause of a simple fault without guessing or forcing parts.",
        "review_prompts": ["Why test only one change at a time?", "When should you stop a repair and call a qualified person?"],
        "source_ids": ["osha-hand-tools", "doe-energy-saver", "extension-cooperative"],
    },
    "repair-parts-manuals": {
        "level_goal": "Read a manual and match a replacement part to the original limits.",
        "practice": "Find the model number and part list for one item you own.",
        "check": "Explain which part number you need and why a look-alike part could be unsafe.",
        "project": "Make a parts card for one appliance with model, fuse and stop rules.",
        "payoff": "You can choose the right part or decide to leave the job to a qualified person.",
        "review_prompts": ["What makes a substitute part safe to use?", "Where do you find the exact part number for an item?"],
        "source_ids": ["osha-hand-tools", "extension-cooperative"],
    },
    "repair-maintenance-log": {
        "level_goal": "Set simple check dates and keep a repair record for household items.",
        "practice": "Start a one-page maintenance log for three items in your home.",
        "check": "List the check interval, last repair and stop rule for each logged item.",
        "project": "Run one monthly maintenance walk-through and record the results.",
        "payoff": "You can catch small faults early and see when replacement is the safer choice.",
        "review_prompts": ["Why does a written log help a later repair?", "Which items should never be opened by a beginner?"],
        "source_ids": ["doe-energy-saver", "extension-cooperative", "osha-hand-tools"],
    },
    "planning-emergency-kit": {
        "level_goal": "Build a basic kit with safe water, food and household needs, then set a review date.",
        "practice": "List one gallon of water per person per day for several days and the shelf-stable food your household will eat.",
        "check": "Name the kit items, their storage place and the yearly review date.",
        "project": "Assemble one basic kit and label every item with its review date.",
        "payoff": "You can prepare several days of safe supplies and keep the kit ready to use.",
        "review_prompts": ["How much water does Ready.gov advise storing per person per day?", "Why is a yearly kit review important?"],
        "source_ids": ["ready-kit", "cdc-preparedness", "redcross-prepare"],
    },
    "planning-communication-drills": {
        "level_goal": "Write contacts, a meeting place and an out-of-area contact, then practice the plan.",
        "practice": "Write a one-page contact card and walk one meeting point route with your household.",
        "check": "Explain what each person does if phones fail and where you meet.",
        "project": "Run a short household check-in drill and record what went well.",
        "payoff": "You can reach your household and meet safely even when phone service fails.",
        "review_prompts": ["Why use an out-of-area contact?", "How often should you practice the plan?"],
        "source_ids": ["ready-plan", "cdc-preparedness", "redcross-prepare"],
    },
    "planning-continuity-review": {
        "level_goal": "Plan two weeks of household needs and review the gaps calmly.",
        "practice": "List water, food, medicine, power and money needs for fourteen days.",
        "check": "Spot the two biggest gaps in your two-week list and name one fix for each.",
        "project": "Write a two-week household continuity sheet and review it with everyone at home.",
        "payoff": "You can turn a long outage into a set of small planned steps.",
        "review_prompts": ["What belongs in a two-week plan beyond food and water?", "How do you review a plan without buying everything at once?"],
        "source_ids": ["ready-plan", "ready-kit", "extension-cooperative"],
    },
    "shelter-heating-carbon-monoxide": {
        "level_goal": "Recognize carbon monoxide danger and keep every fuel-burning appliance outside living spaces.",
        "practice": "Check where your heating appliances vent and confirm no generator or grill is used indoors.",
        "check": "State the rule for generators and grills and the first action when a carbon monoxide alarm sounds.",
        "project": "Make a home heating safety card with the alarm sound, fresh-air plan and emergency number.",
        "payoff": "You can heat your home safely and react at once to carbon monoxide warning signs.",
        "review_prompts": ["Why is carbon monoxide hard to notice?", "Where is it safe to run a fuel generator?"],
        "source_ids": ["cpsc-co", "usfa-prevention", "ready-shelter"],
    },
    "shelter-indoor-emergency": {
        "level_goal": "Follow official instructions to shelter in place or evacuate without guessing.",
        "practice": "Write how you would close one room safely if officials ordered shelter in place.",
        "check": "Explain how you would learn whether to shelter or leave during a real emergency.",
        "project": "Make a shelter-or-evacuate decision card for your home with routes and contacts.",
        "payoff": "You can choose the right shelter action from official advice and act calmly.",
        "review_prompts": ["Who decides whether you shelter in place or evacuate?", "What should you avoid while leaving in a flood or smoke?"],
        "source_ids": ["ready-shelter", "cdc-preparedness", "ready-plan"],
    },
    "shelter-weatherproofing": {
        "level_goal": "Reduce drafts and moisture with safe, reversible, low-cost steps.",
        "practice": "Find one drafty door or window and note a reversible fix that keeps vents clear.",
        "check": "Name two places you can stop heat loss without climbing or blocking ventilation.",
        "project": "Weatherproof one room with draft strips or film and record the change.",
        "payoff": "You can keep a room warmer and drier with simple, safe fixes.",
        "review_prompts": ["Why must vents and flues stay clear?", "Which weatherproofing jobs need a qualified person?"],
        "source_ids": ["ready-shelter", "nws-safety", "doe-energy-saver"],
    },
    "fire-cooking-safety": {
        "level_goal": "Set up cooking heat with clearance, supervision and a plan to put it out.",
        "practice": "Check the stove area for nearby burnables and write your before-cooking checklist.",
        "check": "List the rules for pot handles, clearance, fuel stoves and unattended cooking.",
        "project": "Make a before-you-cook fire safety card for the kitchen and outdoor stove.",
        "payoff": "You can cook with open heat or a stove without letting a small flame spread.",
        "review_prompts": ["Where should a fuel-burning stove or grill be used?", "What do you do when a pan fire does not go out at once?"],
        "source_ids": ["usfa-prevention", "nfpa-home", "cpsc-co"],
    },
    "fire-smoke-alarms-extinguishers": {
        "level_goal": "Test and maintain smoke alarms and know the narrow limits of an extinguisher.",
        "practice": "Press the test button on each smoke alarm and write the month and result on a card.",
        "check": "State where alarms belong, how often to test them and when to replace them.",
        "project": "Run a full smoke alarm check and write an escape-and-call plan for your home.",
        "payoff": "You can keep working smoke alarms and choose escape over fighting a fire.",
        "review_prompts": ["How often should smoke alarms be tested?", "When is it safe to use a fire extinguisher?"],
        "source_ids": ["usfa-prevention", "nfpa-home", "cpsc-co"],
    },
    "fire-wildfire-preparedness": {
        "level_goal": "Reduce dry fuels near the home and leave early when wildfire officials give the order.",
        "practice": "Walk the outside of your home and list dry fuel, firewood and gas cylinders near walls or vents.",
        "check": "Explain what you would move first and when you would leave.",
        "project": "Write a wildfire evacuation card with kit location, route and two contacts.",
        "payoff": "You can make your home safer from embers and leave early when warned.",
        "review_prompts": ["What dry fuels should stay away from walls and vents?", "When should you leave during a wildfire warning?"],
        "source_ids": ["usfa-prevention", "ready-plan", "nfpa-home"],
    },
}

EXTRA_LESSONS: Dict[str, Dict[str, Any]] = {
    "repair-troubleshooting": {
        "story": "A small fan rattles and stops. You have a notebook, a screwdriver and time to test one idea at a time instead of guessing.",
        "hook": "What is the first step when a small machine misbehaves?",
        "objectives": ["Write the symptom in plain words.", "List likely causes and test one at a time.", "Stop and call a qualified person for mains or sealed parts."],
        "steps": [
            _mc("When the small fan rattles, what is the first troubleshooting step?", ["Unplug it, then write the symptom in plain words", "Spray oil into every opening", "Order a new motor at once"], "Unplug it, then write the symptom in plain words", "Unplugging removes power first, and a clear symptom note guides one safe test.", "Look for the step that makes the item safe and describes the fault."),
            _tf("Testing several repair changes at the same time makes it clearer which fix worked.", False, "Change one thing, test, and write the result so the evidence stays clear.", "Think about how you know what helped."),
            _ord("Put these troubleshooting steps in order.", ["Write the symptom", "Test one likely cause", "Record the result and decide next"] , "A symptom first, then one test, then a written result keeps fault-finding calm.", "Describe the fault before testing a cause."),
            _sc("The fan's power cord is damaged and shows bare copper. What is the safe choice?", "Stop, do not handle the damaged mains cord and get a qualified person to replace or repair it", "Wrap tape over the copper and plug it back in", "Open the wall socket to trace the fault", "Damaged mains cords are replaced or repaired by qualified people; beginners do not patch them.", "Choose the option that keeps mains power out of untrained hands."),
        ],
        "order": ["Write the symptom", "Test one likely cause", "Record the result and decide next"],
        "final": _final("A table lamp fails and you find a loose low-voltage battery contact. What is the right plan?", "Restore the correct contact, test on the battery pack and record the result", "Push a higher-voltage charger into it to test faster", "Open the wall switch to look for a fault", "Low-voltage contact checks are a safe beginner task; mains faults belong to a qualified person."),
        "principles": ["Unplug or switch off before inspecting.", "Test one likely cause at a time.", "Stop and get qualified help for mains or sealed parts."],
    },
    "repair-parts-manuals": {
        "story": "A blender needs a new fuse and a shed latch needs a bolt. The maker's manual is in the drawer, and a jar of odd parts sits nearby.",
        "hook": "How do you know a replacement part is the right one?",
        "objectives": ["Find the model number and exact part number.", "Match ratings for the same job.", "Refuse unsafe substitutes and ask for help on safety parts."],
        "steps": [
            _mc("Before buying a replacement fuse for the blender, what should you read?", ["The maker's manual and the fuse rating shown for the model", "A random social post about blenders", "Only the color of the old fuse"], "The maker's manual and the fuse rating shown for the model", "The manual lists the exact part or rating that keeps the appliance safe.", "Find the source that names the correct rating."),
            _tf("A longer screw or stronger bolt is always a safe substitute for the original part.", False, "A different size or strength can crack the housing or strip the thread; match the original part.", "Think about extra force on the material."),
            _ord("Put these steps in order before ordering a part.", ["Find the model number", "Look up the part in the manual", "Check the rating and order an exact match"], "Model number, manual lookup, then an exact match prevents unsafe guesswork.", "Start by identifying the exact model."),
            _sc("The manual calls for a specific rated part, but only a cheap look-alike is in stock. What do you do?", "Wait for the exact rated part or ask a qualified repair person for advice", "Use the look-alike because it fits the hole", "Cut the look-alike to make it fit", "Ratings and fit protect the appliance and the user; look-alike parts can overheat or fail.", "Choose the option that keeps the maker's limit."),
        ],
        "order": ["Find the model number", "Look up the part in the manual", "Check the rating and order an exact match"],
        "final": _final("A borrowed replacement battery has the wrong voltage for your low-voltage headlamp. What is best?", "Use only a battery with the correct voltage and chemistry listed in the manual", "Force the battery in and ignore the voltage", "Try a higher-voltage battery to make it brighter", "Matching voltage and chemistry is the basic safety rule for any battery replacement."),
        "principles": ["Find the model number before searching for parts.", "Match the exact rating and size from the manual.", "Refuse unsafe substitutes on mains, gas or pressure parts."],
    },
    "repair-maintenance-log": {
        "story": "A household list of small problems keeps growing: a loose hinge, a smoky lamp and a squeaky bicycle. A single log page can bring calm order.",
        "hook": "How does a simple log prevent sudden breakdowns?",
        "objectives": ["List items that need regular checks.", "Set simple dates and record repairs.", "Know when to stop and retire an unsafe item."],
        "steps": [
            _mc("What belongs in a preventive maintenance log for household items?", ["Item name, check date, what was found and what you did", "Only the brand name", "A list of tools you want to buy"], "Item name, check date, what was found and what you did", "A simple record shows patterns and reminds you when the next check is due.", "Pick the option that helps next time."),
            _tf("If the same item has failed several times after careful repairs, replacing it may be safer than another fix.", True, "A repeat failure can point to hidden damage; a log helps you see when to retire an item.", "Think about patterns over time."),
            _ord("Put these maintenance log steps in order.", ["List items and check dates", "Inspect and record what you find", "Set the next date or retire the item"], "Listing, inspecting and scheduling keep maintenance small and regular.", "Plan the check before looking at the item."),
            _sc("A repair just fixed an item that failed twice before. What should you do with your maintenance log?", "Record the repair, set an earlier next check and note that a repeat failure may mean replacement", "Erase the earlier entries so the log looks tidy", "Stop checking the item because it works today", "A log turns scattered checks into history; repeated failures are a signal to check again sooner or replace the item.", "Pick the option that keeps the record honest and useful."),
        ],
        "order": ["List items and check dates", "Inspect and record what you find", "Set the next date or retire the item"],
        "final": _final("The log shows a gas heater has failed two checks and smells odd. What is the safest action?", "Stop using it and call a qualified gas technician before using it again", "Write it in the log and ignore the smell", "Try to tighten the gas pipe yourself", "Gas faults are not beginner repairs; stop, ventilate if safe and call a qualified technician."),
        "principles": ["Log the item, date and result.", "Use small regular checks to catch faults early.", "Retire repeated failures and call qualified help for gas, mains or brakes."],
    },
    "planning-emergency-kit": {
        "story": "A storm warning appears on the radio. The shopping list is long, but a calm household kit is mostly things you already own plus a review date.",
        "hook": "What makes an emergency kit easy to trust?",
        "objectives": ["Store safe water and food for several days.", "Include household medicines, light and radio.", "Review the kit and rotate expired items each year."],
        "steps": [
            _mc("How much water does Ready.gov advise storing for drinking and sanitation?", ["At least one gallon per person per day for several days", "One cup per person in total", "Water is not part of a basic kit"], "At least one gallon per person per day for several days", "Ready.gov advises at least one gallon of water per person per day for several days, for drinking and sanitation.", "Think in gallons per person per day."),
            _tf("An emergency kit only needs to be packed once and never checked again.", False, "Ready.gov advises reviewing the kit and replacing expired items; check water, food and medicines regularly.", "Think about food dates and changing household needs."),
            _ord("Put these kit steps in order.", ["Plan water and food for several days", "Collect light, radio, first aid and medicines", "Label items and set a yearly review date"], "Needs first, supplies next, then labels and a review date keep the kit usable.", "Start with the daily basics."),
            _sc("You find a can in the emergency kit that is swollen and dented. What does Ready.gov advise?", "Discard it, because canned goods that are swollen, dented or corroded should be thrown out", "Keep it for a rainy day", "Open it and smell it to decide", "Ready.gov says to discard expired cans or cans that are swollen, dented or corroded.", "Choose the option that follows official kit advice."),
        ],
        "order": ["Plan water and food for several days", "Collect light, radio, first aid and medicines", "Label items and set a yearly review date"],
        "final": _final("You open the kit and find a swollen can and cloudy bottled water. What should you do?", "Discard the swollen can and questionable water, then restock and reset the review date", "Keep them because they were already paid for", "Mix the can into soup and hope it is fine", "Swollen cans and unclear water can make people sick; replace them and refresh the kit."),
        "principles": ["Store at least one gallon of water per person per day for several days.", "Keep the kit small, labeled and easy to carry.", "Review yearly and replace expired or damaged items."],
    },
    "planning-communication-drills": {
        "story": "Phones fail during a power cut and the household is split between work and school. A small written contact plan tells everyone what to do next.",
        "hook": "How do people find each other when phones stop working?",
        "objectives": ["Write contacts, meeting places and an out-of-area contact.", "Agree who checks in and when.", "Practice the plan twice a year."],
        "steps": [
            _sc("Phone service fails during an outage. What is the best first step in your communication plan?", "Follow the written plan: go to the agreed meeting place and try the out-of-area contact", "Keep calling until a phone works", "Walk into the affected area to look for others", "A pre-written meeting place and out-of-area contact work even when local phones are busy or down.", "Pick the answer that uses a plan made before the outage."),
            _mc("Why is an out-of-area contact useful in a local emergency?", ["They can pass messages when local lines are busy or down", "They replace the need for a meeting place", "They are always the first to arrive"], "They can pass messages when local lines are busy or down", "A contact outside the area may still have working service and can relay check-ins.", "Think about phone lines in the affected area."),
            _tf("Practicing the household plan twice a year helps people act faster in a real emergency.", True, "A short drill makes the meeting place and check-in steps familiar before stress hits.", "Think about how practice helps under pressure."),
            _ord("Put these drill steps in order.", ["Read the written plan together", "Walk to the meeting place", "Check in and note one improvement"], "Reading, walking and reviewing turn a plan on paper into a real skill.", "Start by reading the plan as a group."),
        ],
        "order": ["Read the written plan together", "Walk to the meeting place", "Check in and note one improvement"],
        "final": _final("A storm warning is active but your usual meeting place lies near a flooded road. What is best?", "Use an alternative safe meeting place named in advance and tell everyone", "Drive through the flood water to reach the usual place", "Cancel the plan and stay scattered", "Flexible plans with a safe backup meeting place and official advice keep people out of danger."),
        "principles": ["Write contacts and meeting places where everyone can find them.", "Add an out-of-area contact and a check-in time.", "Practice twice a year and update the plan."],
    },
    "planning-continuity-review": {
        "story": "A long outage could close roads and cut power for two weeks. Instead of panic buying, the household sits down with a pencil and reviews real needs.",
        "hook": "What does a two-week household plan need beyond food and water?",
        "objectives": ["Plan water, food, medicine, power and money for two weeks.", "Find the biggest gaps and fix one at a time.", "Review the plan with everyone at home."],
        "steps": [
            _mc("Which list best fits a two-week household continuity plan?", ["Water, food, medicine, power, money and contacts", "Only a shopping list for snacks", "A list of every tool you ever wanted"], "Water, food, medicine, power, money and contacts", "A useful plan covers daily needs, health and communication, not just food.", "Think about what runs out first in a long outage."),
            _tf("A two-week review should look for gaps and pick one or two small fixes at a time.", True, "Small fixes are easier to finish and keep the plan realistic and affordable.", "Think about how plans stay doable."),
            _ord("Put these continuity steps in order.", ["List needs for two weeks", "Mark the biggest gaps", "Fix one gap and review with the household"], "Listing, spotting gaps and fixing one at a time keeps the plan clear and calm.", "See all the needs before choosing a gap."),
            _sc("A neighbor plans to store fuel cans in a hallway and test a generator inside the garage. What is the safe reply?", "No. Fuel-burning equipment can release carbon monoxide; keep it outside and away from doors and windows", "Yes, if the garage door stays closed", "Yes, if the cans have tight lids", "Fuel-burning equipment releases carbon monoxide; fuel and generators belong outdoors and away from doors and windows.", "Think about invisible fumes from burning fuel."),
        ],
        "order": ["List needs for two weeks", "Mark the biggest gaps", "Fix one gap and review with the household"],
        "final": _final("Your two-week list has plenty of food but no plan for a medicine that needs refrigeration. What is the best response?", "Talk to a pharmacist or doctor about a safe plan for the medicine and note it in the plan", "Ignore the medicine because food is covered", "Store the medicine beside a fuel generator", "Medicines need professional advice and safe storage; add the expert step to your plan."),
        "principles": ["Plan beyond food and water.", "Find gaps and fix one at a time.", "Review the plan with the whole household."],
    },

    "shelter-heating-carbon-monoxide": {
        "story": "The power is out and the house is cold. A fuel heater sits in the shed and the family is looking for a warm room.",
        "hook": "What is the hidden danger when you heat with fuel?",
        "objectives": ["Keep generators, grills and fuel heaters out of enclosed spaces.", "Recognize carbon monoxide warning signs.", "Move to fresh air and call emergency services when an alarm sounds."],
        "steps": [
            _sc("The power is out and someone wants to run a fuel generator in the garage to heat a room. What is the safe answer?", "No. Run generators outdoors only, away from doors, windows and vents", "Yes, if the garage door is open a little", "Yes, but only for an hour", "Never run a generator, charcoal grill or fuel-burning heater inside a home, garage, basement or other enclosed space; carbon monoxide can build up and kill.", "Choose the rule that keeps combustion outdoors."),
            _mc("What is carbon monoxide?", ["An invisible, odorless gas that can kill in a closed space", "A strong smell from a heater", "A harmless hit of water vapor"], "An invisible, odorless gas that can kill in a closed space", "Carbon monoxide comes from burning fuel and gives no reliable warning by smell or sight.", "Think about a gas you cannot see or smell."),
            _tf("A carbon monoxide alarm is a good reason to open a window and go back to sleep once it stops.", False, "Move everyone to fresh air and call emergency services; do not re-enter until responders say it is safe.", "Think about what the alarm is warning you about."),
            _ord("Put these carbon monoxide steps in order.", ["If an alarm sounds, move everyone to fresh air", "Call emergency services from outside", "Wait for responders before re-entering"], "Fresh air and emergency help come first; only responders clear the building for return.", "Get people out of the building before calling."),
        ],
        "order": ["If an alarm sounds, move everyone to fresh air", "Call emergency services from outside", "Wait for responders before re-entering"],
        "final": _final("A heater smells odd and a person nearby feels dizzy and sick. What is the safest plan?", "Move everyone to fresh air, call emergency services and stop using the heater until a qualified technician checks it", "Turn the heater up to clear the smell", "Lie down near the heater and wait", "Dizziness with fuel heating can mean carbon monoxide poisoning; fresh air and emergency help are urgent."),
        "principles": ["Never burn fuel in an enclosed space.", "Carbon monoxide is invisible and odorless.", "Alarm or symptoms mean fresh air and emergency services."],
    },
    "shelter-indoor-emergency": {
        "story": "An official warning interrupts the evening radio. Outside there is smoke and blocked roads, and the household must decide quickly whether to stay inside or leave.",
        "hook": "Who tells you whether to shelter in place or evacuate?",
        "objectives": ["Follow official shelter or evacuation instructions.", "Prepare a safe room only when told.", "Leave by the safest route with your kit."],
        "steps": [
            _mc("During a community emergency, who should you follow for shelter-in-place or evacuation orders?", ["Local officials and emergency services", "A neighbor's guess", "A random online comment"], "Local officials and emergency services", "Officials know the hazard, routes and safe shelters for your area.", "Choose the source that has official information."),
            _tf("Shelter in place means you stay inside a safe building and close it up when officials say to.", True, "Official shelter-in-place advice tells you when to stay inside and how to reduce outside air coming in.", "Think about staying inside on purpose."),
            _ord("Put these evacuation steps in order.", ["Check the official instruction and route", "Take your kit and leave by the safe route", "Check in with your household at the meeting place"], "Official advice first, then a safe route with your kit, then check in.", "Confirm the order before moving."),
            _sc("Officials order evacuation, but the shortest road is under flood water. What do you do?", "Take the official safe route and never drive or walk into flood water", "Drive fast through the flooded road", "Wait in the flooded street for the water to drop", "Flood water hides hazards and can sweep people and cars away; use the official safe route.", "Choose the route that avoids the hazard."),
        ],
        "order": ["Check the official instruction and route", "Take your kit and leave by the safe route", "Check in with your household at the meeting place"],
        "final": _final("Smoke is outside and officials say shelter in place. What is the best step?", "Go inside, close windows and doors, seal gaps as advised and listen for updates", "Open all windows for fresh air", "Stand on the porch to watch the smoke", "Shelter-in-place advice aims to keep smoke out until officials give the all-clear."),
        "principles": ["Follow local officials for shelter or evacuation.", "Seal a safe room only when advised.", "Never enter flood water or smoke on foot or by car."],
    },
    "shelter-weatherproofing": {
        "story": "Cold air slides under the back door and the bedroom window fogs each morning. Simple fixings can make the room warmer without a ladder or a big bill.",
        "hook": "What small fixes keep heat in and moisture out?",
        "objectives": ["Find drafts and moisture sources.", "Use simple, reversible fixes that keep vents clear.", "Know which jobs need a qualified person."],
        "steps": [
            _mc("Which low-cost weatherproofing step is safe and reversible?", ["Adding a draft strip to a door that still closes and keeps vents clear", "Sealing every vent in the room", "Climbing on the roof to patch shingles"], "Adding a draft strip to a door that still closes and keeps vents clear", "Draft strips slow air leaks, are easy to remove and do not block vital ventilation.", "Pick the option that keeps fresh air moving."),
            _tf("It is safe to block heating appliance vents and flues with insulation to keep heat inside.", False, "Vents and flues must stay clear; blocking them can trap carbon monoxide and cause a deadly buildup.", "Think about where exhaust gases go."),
            _ord("Put these weatherproofing steps in order.", ["Find where cold air enters", "Apply a reversible draft fix", "Check the room stays dry and vents stay clear"], "Find the leak, fix it, then check ventilation and moisture stay safe.", "Look for the leak before fixing it."),
            _sc("A room feels cold, so someone suggests sealing the only air vent to keep the heat in. What is the safe response?", "Keep the vent clear; move or insulate near it instead, because fresh air removes moisture and fumes", "Seal the vent completely", "Put a blanket over the vent", "Fresh air movement removes moisture and fumes; weatherproofing must not seal a room or block ventilation.", "Choose the option that keeps fresh air moving."),
        ],
        "order": ["Find where cold air enters", "Apply a reversible draft fix", "Check the room stays dry and vents stay clear"],
        "final": _final("A window pane is cracked and the renter wants to stop the draft today. What is the safest beginner step?", "Use removable film or a draft strip that keeps the vent clear, and ask the owner for glass repair", "Replace the glass alone from a ladder", "Block the room's air vent with blankets", "Temporary removable fixes are safe for a renter; roof, glass and gas work belongs to qualified people."),
        "principles": ["Stop drafts with simple reversible fixes.", "Never block vents or flues.", "Leave roof, gas and electrical work to qualified people."],
    },
    "fire-cooking-safety": {
        "story": "The family is cooking on a camp stove and a kitchen hob at the same time. The wind shifts and a pot handle points into the walkway.",
        "hook": "What must be ready before you light any cooking flame?",
        "objectives": ["Keep clearance and turn pot handles safely.", "Use fuel stoves and grills outdoors only.", "Stay with cooking heat until it is completely out."],
        "steps": [
            _mc("Which setup is safest for a camp stove?", ["Outdoors, on a level spot, away from doors, windows and tents", "Inside a tent to keep warm", "Inside a garage beside the door"], "Outdoors, on a level spot, away from doors, windows and tents", "Fuel stoves make carbon monoxide; using them outdoors protects everyone from fumes and fire.", "Think about where the exhaust goes."),
            _tf("Pot handles should be turned toward the back of the stove so they cannot be bumped.", True, "Turning handles inward keeps people from knocking over hot pans and prevents burns and spills.", "Think about a passer-by in a narrow kitchen."),
            _ord("Put these cooking fire steps in order.", ["Clear burnable items away from the stove", "Light and watch the cooking heat", "Put the flame out and confirm it is cool"], "Clearance before lighting, attention while cooking and a cold finish prevent fires.", "Prepare the area before lighting."),
            _sc("A pan of oil catches fire on the stove. What do you do?", "Stay calm, turn off the heat if safe, cover the pan with a lid if you can do so safely, and call the fire department if it does not go out at once", "Throw water on the oil fire", "Carry the burning pan outside through the room", "Water spreads oil fires and carrying a burning pan risks burns and spreading fire; small pan fires need the lid or the fire department.", "Choose the option that avoids water and spreading the fire."),
        ],
        "order": ["Clear burnable items away from the stove", "Light and watch the cooking heat", "Put the flame out and confirm it is cool"],
        "final": _final("You must step away for a moment while a pot is simmering. What is the best choice?", "Turn off the heat before leaving the kitchen", "Leave it cooking and trust the timer", "Move the pot to the floor and go", "Unattended cooking is a leading cause of home fires; turn the heat off before you leave."),
        "principles": ["Keep clearance around cooking heat.", "Use fuel stoves and grills outdoors only.", "Never leave cooking unattended; put the flame out fully."],
    },
    "fire-smoke-alarms-extinguishers": {
        "story": "A smoke alarm chirps in the hallway at night. A small extinguisher hangs by the kitchen door, and the family needs to know what each one means.",
        "hook": "What chores keep a smoke alarm working, and when should you leave a fire alone?",
        "objectives": ["Place, test and replace smoke alarms correctly.", "Get outside and call the fire department.", "Use an extinguisher only on a small fire with a clear exit."],
        "steps": [
            _mc("How often should you test smoke alarms with the test button?", ["At least once a month", "Once every ten years", "Only when they chirp"], "At least once a month", "USFA advises testing smoke alarms at least monthly with the test button.", "Think of a small regular habit."),
            _tf("Smoke alarms should be replaced 10 years from the date they were made.", True, "USFA advises replacing smoke alarms 10 years from the manufacture date.", "It is a long but fixed age."),
            _ord("Put these fire alarm steps in order.", ["Hear the alarm and get everyone outside", "Stay outside at the meeting place", "Call the fire department from outside"], "Escape first, stay out and call from outside; never go back inside.", "Get people out before making the call."),
            _sc("A small bin fire is burning in the corner and you have never used an extinguisher. What should you do?", "Get outside, stay outside and call the fire department", "Block the exit and try to fight it", "Open a window and leave it burning", "Only use an extinguisher if trained, the fire is small and you have a clear exit; otherwise escape and call for help.", "Choose the option that keeps your exit open."),
        ],
        "order": ["Hear the alarm and get everyone outside", "Stay outside at the meeting place", "Call the fire department from outside"],
        "final": _final("The smoke alarm chirps once at dinner time and stops. What is the best response?", "Check the alarm, replace the battery or alarm as needed and test it again", "Ignore the chirp because it stopped", "Remove the battery to stop the noise", "A chirp warns of low battery or a fault; test and fix it so the alarm works when needed."),
        "principles": ["Put smoke alarms in bedrooms, outside sleeping areas and on every level.", "Test monthly and replace alarms at 10 years.", "Get out, stay out and call from outside."],
    },
    "fire-wildfire-preparedness": {
        "story": "Dry wind blows across the garden and a wildfire warning is on the radio. Dry grass and firewood sit close to the shed wall.",
        "hook": "What can you do before a wildfire is near to protect your home?",
        "objectives": ["Keep dry fuels away from walls and vents.", "Prepare a wildfire evacuation card.", "Leave early when officials give the order."],
        "steps": [
            _mc("Which items should be moved away from walls and vents before fire season?", ["Dry grass, leaves, firewood and propane cylinders", "Metal garden tools", "Water buckets"], "Dry grass, leaves, firewood and propane cylinders", "Dry fuels and gas cylinders near a building can catch embers or feed a fire.", "Pick the things that burn or are pressurized."),
            _tf("During a wildfire warning, it is safe to wait until you see flames before leaving.", False, "Leave early when officials order it; smoke and fast wind can cut roads and block escape.", "Think about how fast wind can push fire."),
            _ord("Put these wildfire steps in order.", ["Clear dry fuel from near walls and vents", "Prepare your kit and evacuation route", "Leave early when officials tell you"], "Clear fuels first, prepare kit and route next, then leave early when told.", "Reduce the fuel before planning the exit."),
            _sc("A neighbor says they will stay to spray the roof with a garden hose. What is the safer choice for you?", "Leave early as officials advise and keep the route clear for firefighters", "Climb the roof and hose it down", "Wait until the fire is on the fence", "Roof work is dangerous and staying late blocks rescue routes; early evacuation is safer.", "Choose the option that puts people before property."),
        ],
        "order": ["Clear dry fuel from near walls and vents", "Prepare your kit and evacuation route", "Leave early when officials tell you"],
        "final": _final("Ash is falling and the wildfire warning says prepare to leave. What should you do now?", "Put your kit in the car, tell everyone the route and be ready to leave early", "Wait for flames on the hill before packing", "Start burning garden waste before you go", "Early preparation and leaving before roads are blocked gives your household the best chance of safety."),
        "principles": ["Keep dry fuels and cylinders away from walls and vents.", "Prepare a kit, route and contacts before fire season.", "Follow bans and leave early when officials order."],
    },
}

EXTRA_FIELD_TASKS: Dict[str, Dict[str, Any]] = {
    "repair-troubleshooting": {
        "title": "Write a five-line fault sheet for one item",
        "steps": [
            "Pick one small unplugged item that misbehaves and write the symptom in one sentence.",
            "List three likely causes and circle the easiest safe one to check.",
            "Test that one cause, write the result and set a stop rule for qualified help.",
        ],
        "tools": ["Notebook", "Pencil", "Basic hand tools"],
    },
    "repair-parts-manuals": {
        "title": "Make a parts card for one appliance",
        "steps": [
            "Find the model number on the label and write it on a card.",
            "Look up one common part or fuse rating in the manual.",
            "Write the exact part number and one stop rule for safety parts.",
        ],
        "tools": ["Maker's manual", "Index card", "Pen"],
    },
    "repair-maintenance-log": {
        "title": "Start a household maintenance log page",
        "steps": [
            "List three household items and one simple check for each.",
            "Inspect one item now and write what you see and the date.",
            "Set the next check date and note any item that needs qualified help.",
        ],
        "tools": ["Notebook", "Pencil", "Calendar"],
    },
    "planning-emergency-kit": {
        "title": "Label and date your basic household kit",
        "steps": [
            "Count the people in your home and list water at one gallon per person per day for several days.",
            "Add food, light, radio, first aid and medicines already at home.",
            "Put a review date on the lid and remove any swollen or expired item.",
        ],
        "tools": ["Strong bag or bin", "Label tape", "Marker"],
    },
    "planning-communication-drills": {
        "title": "Make a family contact card and walk a meeting point",
        "steps": [
            "Write two contacts, one out-of-area contact and a safe meeting place on a card.",
            "Walk to the meeting place with your household and time the route.",
            "Agree a check-in time and note one improvement on the card.",
        ],
        "tools": ["Index card", "Pen", "Local map"],
    },
    "planning-continuity-review": {
        "title": "Draw a two-week household needs sheet",
        "steps": [
            "List water, food, medicine, power, money and contacts for fourteen days.",
            "Mark the two biggest gaps with a star.",
            "Choose one small fix for one gap and write who will do it.",
        ],
        "tools": ["Paper", "Pencil", "Calendar"],
    },
    "shelter-heating-carbon-monoxide": {
        "title": "Make a home heating safety card",
        "steps": [
            "Write where each fuel heater, generator or grill is allowed to run (outdoors only).",
            "Listen for the carbon monoxide alarm sound and write the fresh-air step and emergency number.",
            "Read the card with everyone in the home and post it near the heating control.",
        ],
        "tools": ["Index card", "Pen", "Emergency number"],
    },
    "shelter-indoor-emergency": {
        "title": "Write a shelter-or-evacuate decision card",
        "steps": [
            "Write where you get official instructions and two safe evacuation routes.",
            "List what you need to close one safe room if officials order shelter in place.",
            "Add the rule: leave flood water and smoke by a safe route and call for help.",
        ],
        "tools": ["Paper", "Local map", "Marker"],
    },
    "shelter-weatherproofing": {
        "title": "Fix one draft without blocking a vent",
        "steps": [
            "Find one drafty door or window and note where cold air enters.",
            "Apply a removable draft strip or window film while keeping vents and flues clear.",
            "Check the room later for dryness, warmth and working ventilation.",
        ],
        "tools": ["Draft strip or window film", "Scissors", "Damp cloth"],
    },
    "fire-cooking-safety": {
        "title": "Make a before-you-cook fire safety card",
        "steps": [
            "Write clearance, pot-handle and no-burnables rules for your stove.",
            "Add the outdoor-only rule for camp stoves and grills.",
            "Write the pan-fire step and when to get out and call the fire department.",
        ],
        "tools": ["Index card", "Pen"],
    },
    "fire-smoke-alarms-extinguishers": {
        "title": "Test smoke alarms and note the 10-year date",
        "steps": [
            "Press the test button on each smoke alarm and write the month and result.",
            "Find the manufacture date on the back of one alarm and note when it is 10 years old.",
            "Write an outside meeting place and the rule to call the fire department from outside.",
        ],
        "tools": ["Step stool or chair", "Notebook", "Pen"],
    },
    "fire-wildfire-preparedness": {
        "title": "Walk your home and list dry fuels",
        "steps": [
            "Walk around the outside of your home and list dry grass, leaves, firewood and gas cylinders near walls or vents.",
            "Write which item you would move first and who can help without climbing.",
            "Make an evacuation card with kit location, route and two contacts.",
        ],
        "tools": ["Notebook", "Pen", "Local map"],
    },
}

EXTRA_GLOSSARY: List[Dict[str, str]] = [
    {"term": "symptom", "definition": "The sign a fault shows, such as a rattle, a leak or a light that will not turn on."},
    {"term": "model number", "definition": "The maker's code for an exact product, printed on a label and used to find manuals and parts."},
    {"term": "maintenance log", "definition": "A written record of checks, repairs and next dates for household items."},
    {"term": "emergency kit", "definition": "A small set of water, food, light, radio, first aid and medicines kept ready for several days."},
    {"term": "out-of-area contact", "definition": "A person far enough away to pass messages when local phone lines are busy or down."},
    {"term": "meeting place", "definition": "A safe, agreed spot where a household gathers when phones fail."},
    {"term": "continuity plan", "definition": "A written plan for keeping a household's basic needs met during a long outage."},
    {"term": "draft", "definition": "Cold air leaking into a building through gaps around doors, windows and walls."},
    {"term": "smoke alarm", "definition": "A device that sounds a loud warning when smoke reaches it; test it monthly and replace it at 10 years."},
    {"term": "wildfire", "definition": "An outdoor fire that spreads through grass, brush or forest and can reach buildings."},
]

EXTRA_TOPIC_GLOSSARY: Dict[str, List[str]] = {
    "repair-troubleshooting": ["troubleshooting", "symptom", "spare part"],
    "repair-parts-manuals": ["model number", "spare part", "torque"],
    "repair-maintenance-log": ["maintenance log", "troubleshooting", "spare part"],
    "planning-emergency-kit": ["emergency kit", "emergency plan", "first in, first out"],
    "planning-communication-drills": ["meeting place", "out-of-area contact", "emergency number"],
    "planning-continuity-review": ["continuity plan", "emergency kit", "emergency plan"],
    "shelter-heating-carbon-monoxide": ["carbon monoxide", "ventilation", "clearance"],
    "shelter-indoor-emergency": ["shelter in place", "evacuate", "emergency plan"],
    "shelter-weatherproofing": ["draft", "insulation", "ventilation"],
    "fire-cooking-safety": ["clearance", "carbon monoxide", "ventilation"],
    "fire-smoke-alarms-extinguishers": ["smoke alarm", "fire extinguisher", "clearance"],
    "fire-wildfire-preparedness": ["wildfire", "evacuate", "clearance"],
}

_NEXT_STEPS = {
    "repair-troubleshooting": "Next: Parts, manuals and safe substitutes, so your fix uses the right rated part.",
    "repair-parts-manuals": "Next: Preventive maintenance log, so small checks stop repeat failures.",
    "repair-maintenance-log": "Next: explore toolcraft or planning to protect the tools and supplies you maintain.",
    "planning-emergency-kit": "Next: Contact plan and practice drills, so people can find each other when phones fail.",
    "planning-communication-drills": "Next: Two-week continuity and review, so the plan covers long outages.",
    "planning-continuity-review": "Next: rehearse one drill and refresh the kit review date every year.",
    "shelter-heating-carbon-monoxide": "Next: Shelter in place or evacuate, so you follow official instructions when the air is unsafe.",
    "shelter-indoor-emergency": "Next: Low-cost weatherproofing, so your shelter stays warm and dry safely.",
    "shelter-weatherproofing": "Next: fire-safety and emergency planning, so your safe room stays safe all year.",
    "fire-cooking-safety": "Next: Smoke alarms and extinguisher limits, so you detect a fire early and know when to leave.",
    "fire-smoke-alarms-extinguishers": "Next: Wildfire readiness around the home, so outside sparks do not start a house fire.",
    "fire-wildfire-preparedness": "Next: run a household evacuation drill with your kit, route and contacts.",
}
for _topic_id, _next in _NEXT_STEPS.items():
    EXTRA_CURRICULUM[_topic_id]["next_step"] = _next



