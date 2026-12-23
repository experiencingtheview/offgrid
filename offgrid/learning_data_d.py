"""Extra Learning Center content: energy, food, security, survival, mechanical, coding, agriculture.

Authored for OffGrid's offline lesson bank. Facts come only from the source
cards listed in ``EXTRA_CURRICULUM`` (NREL, DOE, OSHA, USDA/FSIS/FDA/CDC,
Ready.gov, NWS, CISA/NIST, Python docs, Pro Git, Cooperative Extension, NHTSA,
NIOSH).
"""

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


def _topic(topic_id: str, domain: str, title: str, summary: str, why: str, risk: str, essential: int, keywords: Sequence[str], safety: Sequence[str] = (), prerequisites: Sequence[str] = (), estimated_minutes: int = 12) -> Dict[str, Any]:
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


EXTRA_TOPICS: List[Dict[str, Any]] = [
    _topic(
        "energy-charge-controller-fusing",
        "energy",
        "Charge controllers, fuses and wiring",
        "Match a charge controller, fuse and wire to a small solar panel and battery, and know when an installer is needed.",
        "A controller and fuse protect a battery from overcharging and short circuits.",
        "high",
        4,
        ["charge controller", "fuse", "solar", "battery", "wiring"],
        safety=[
            "Use only low-voltage panels and batteries with components rated for the voltage and current; never work on mains wiring.",
            "Stop and get a qualified solar installer or electrician for any fixed building wiring, permits or uncertain sizing.",
        ],
        prerequisites=["energy-solar-basics"],
        estimated_minutes=15,
    ),
    _topic(
        "energy-power-audit",
        "energy",
        "Honest home power audit",
        "Measure and list what your home really uses each day, then size a safe low-voltage solar plan or call an installer.",
        "A real power audit stops wasted spending and unsafe guesses about solar size.",
        "high",
        5,
        ["audit", "watt-hour", "load", "solar", "installer"],
        safety=[
            "Compute and plan on paper first; fixed home wiring, inverters and grid connections need a qualified installer and local permits.",
            "Stop and call a qualified electrician or solar installer if your plan touches mains, a breaker panel or roof work.",
        ],
        prerequisites=["energy-charge-controller-fusing"],
        estimated_minutes=15,
    ),
    _topic(
        "food-safe-handling",
        "food",
        "Clean, separate, cook, chill",
        "Use the four USDA food-safety steps to keep meals safe and stop germs from spreading in the kitchen.",
        "Most food poisoning at home comes from everyday handling habits that are easy to fix.",
        "medium",
        5,
        ["clean", "separate", "cook", "chill", "thermometer"],
        safety=[
            "Follow current USDA or local food-safety guidance and use a food thermometer; do not eat food left out too long.",
            "Stop and seek medical advice for severe stomach illness, signs of dehydration or illness in a high-risk person.",
        ],
        prerequisites=["food-pantry-planning"],
    ),
    _topic(
        "food-storage-waste-audit",
        "food",
        "Two-week food plan and waste audit",
        "Plan two weeks of meals from what you store, rotate oldest food first and cut waste with a simple audit.",
        "A short plan saves food and makes shortages calmer without unsafe risks.",
        "medium",
        4,
        ["inventory", "two-weeks", "rotate", "waste", "meal"],
        safety=[
            "Discard any can or jar that is swollen, leaking, dented or odd-smelling; use tested storage guidance.",
            "Discard food left at unsafe temperatures and do not taste it; seek medical advice if someone becomes ill.",
        ],
        prerequisites=["food-preservation"],
    ),
    _topic(
        "security-accounts-backups",
        "security",
        "Accounts, two-factor and backups",
        "Protect accounts with unique passphrases, two-factor authentication and tested backups you can restore.",
        "Most account loss starts with a reused password or a backup that was never checked.",
        "medium",
        5,
        ["passphrase", "two-factor", "backup", "restore", "account"],
        safety=[
            "Keep recovery codes and keys offline and private; never share them in chats or photos.",
            "Use only systems you own or have permission to change, and get professional help for a suspected breach.",
        ],
        prerequisites=["security-digital-privacy"],
    ),
    _topic(
        "security-incident-response",
        "security",
        "Lost-device and incident plan",
        "Write a short plan for a lost device or hacked account: contain, report, recover and learn.",
        "A simple plan cuts panic and damage when a device is lost or an account is broken into.",
        "medium",
        4,
        ["lost-device", "contain", "report", "recover", "incident"],
        safety=[
            "Preserve evidence and report the incident to the service and local authorities; do not investigate or counter-attack an intruder.",
            "Keep private data private and ask a qualified security professional for a real breach.",
        ],
        prerequisites=["security-accounts-backups", "security-authorized-testing"],
    ),
    _topic(
        "survival-exposure-protection",
        "survival",
        "Cold, heat and exhaustion limits",
        "Recognize early cold, heat and exhaustion signs, act early and call for help before someone gets worse.",
        "Exposure harms people step by step; early simple actions and a call for help save lives.",
        "high",
        5,
        ["cold", "heat", "exhaustion", "warm", "help"],
        safety=[
            "Treat confusion, slurred speech, fainting or hot dry skin after heat or cold as an emergency: call local emergency services and follow dispatcher instructions.",
            "Stop, get the person out of the weather, remove wet clothing, warm or cool gently and get qualified help; this is general guidance, not medical advice.",
        ],
        prerequisites=["survival-priorities"],
    ),
    _topic(
        "survival-group-drill",
        "survival",
        "Run a daylight lost-person drill",
        "Plan and run a short, supervised daylight drill that practices stopping, sheltering, signaling and calling for help.",
        "Rehearsing the first steps in good light makes them easier to remember in a real scare.",
        "medium",
        3,
        ["drill", "daylight", "signal", "check-in", "supervised"],
        safety=[
            "Run the drill in daylight, well inside a known area, with a supervisor, a head count and a way to call for help.",
            "Stop the drill at once for bad weather, real injury, real danger or anyone leaving the agreed area.",
        ],
        prerequisites=["survival-signaling", "survival-exposure-protection"],
        estimated_minutes=15,
    ),
    _topic(
        "mechanical-troubleshooting",
        "mechanical",
        "Diagnose simple mechanical faults",
        "Use sound, feel and careful checks to find one simple fault at a time and know when a mechanic must take over.",
        "A calm diagnosis saves parts and money and keeps unsafe guesses away from brakes and frames.",
        "high",
        4,
        ["diagnose", "noise", "looseness", "bicycle", "mechanic"],
        safety=[
            "Wear eye protection and secure the item; never open pressurized, fuel or spring-loaded systems.",
            "Stop and see a qualified mechanic for brakes, cracked frames, steering or anything beyond basic checks.",
        ],
        prerequisites=["mechanical-bicycle", "mechanical-fasteners"],
        estimated_minutes=15,
    ),
    _topic(
        "coding-local-automation",
        "coding",
        "Build a tested local automation",
        "Turn one repeated offline chore into a small tested script with clear input, a safe copy and a short note.",
        "A tiny tested automation is the base of every useful local tool.",
        "low",
        4,
        ["script", "function", "test", "backup", "automation"],
        safety=[
            "Work on a copy of your files and test on dummy data before running anything important.",
            "Add a backup and a clear confirmation step before any automation that deletes files; do not automate destructive actions without both.",
        ],
        prerequisites=["coding-functions-tests", "coding-version-control"],
        estimated_minutes=15,
    ),
    _topic(
        "agriculture-seed-saving-records",
        "agriculture",
        "Seed saving and season records",
        "Keep a simple season log, save seed from suitable open-pollinated crops and plan next year from evidence.",
        "Records turn one season into knowledge and saved seed lowers future costs.",
        "low",
        3,
        ["seed", "open-pollinated", "record", "season", "label"],
        safety=[
            "Use clean, dry containers and label seed with crop, date and source; follow local extension and seed-packet guidance.",
            "Save seed only from healthy, labeled plants and get local expert advice before saving or swapping seed from unknown varieties.",
        ],
        prerequisites=["agriculture-crop-rotation", "agriculture-seed-starting"],
    ),
]


EXTRA_CURRICULUM: Dict[str, Dict[str, Any]] = {
    "energy-charge-controller-fusing": {
        "level_goal": "Explain what a charge controller and fuse do and pick parts rated for a small panel and battery.",
        "practice": "Read real labels and draw a fused low-voltage wiring plan on paper.",
        "check": "Explain why mismatched panel, battery and controller ratings are unsafe.",
        "project": "Plan one covered, fused low-voltage solar charging setup for a small battery and mark the professional stop point.",
        "payoff": "You can read solar labels and plan a fused low-voltage charging setup safely.",
        "review_prompts": ["What does a charge controller control?", "When must a qualified installer take over?"],
        "source_ids": ["nrel-solar", "doe-energy-saver", "osha-electrical"],
    },
    "energy-power-audit": {
        "level_goal": "List household loads, calculate daily watt-hours and add a margin for clouds and losses.",
        "practice": "Audit five appliances from their labels and total their daily watt-hours.",
        "check": "Show one daily watt-hour calculation and say which loads need a professional.",
        "project": "Write a one-page home power audit that separates low-voltage practice loads from mains loads.",
        "payoff": "You can measure real daily energy use before choosing any solar equipment.",
        "review_prompts": ["How do you calculate daily watt-hours?", "Why add a margin for clouds and losses?"],
        "source_ids": ["nrel-solar", "doe-energy-saver", "extension-cooperative"],
    },
    "food-safe-handling": {
        "level_goal": "Apply clean, separate, cook and chill to everyday meals and use a fridge thermometer.",
        "practice": "Set a fridge thermometer to 40 F (4 C) or below and label raw and ready foods.",
        "check": "Name the four food-safety steps and the refrigerator and freezer temperature targets.",
        "project": "Run a four-step kitchen check for one meal and record how you kept raw and ready food apart.",
        "payoff": "You can handle, cook and chill food using USDA food-safety steps.",
        "review_prompts": ["What do clean, separate, cook and chill mean?", "How long can perishables stay out?"],
        "source_ids": ["fsis-food-safety", "fda-food", "cdc-food-safety"],
    },
    "food-storage-waste-audit": {
        "level_goal": "Rotate stored food oldest first and plan two weeks of meals from what is on hand.",
        "practice": "Audit one shelf, move oldest safe items to the front and write a waste note.",
        "check": "Explain why swollen cans are discarded without tasting.",
        "project": "Write a two-week meal plan from stored food and log one week of waste to cut.",
        "payoff": "You can plan meals from stored food, rotate stock and stop waste.",
        "review_prompts": ["What does first in, first out mean?", "What do you do with a swollen can?"],
        "source_ids": ["fsis-food-safety", "fda-food", "ready-kit"],
    },
    "security-accounts-backups": {
        "level_goal": "Use unique passphrases, turn on two-factor authentication and test a backup restore.",
        "practice": "Strengthen one account, store recovery codes offline and restore one file from backup.",
        "check": "Explain why a backup is not proven until a restore is tested.",
        "project": "Protect one important account and one important folder, then write the recovery steps on a card.",
        "payoff": "You can lock down an account and prove a backup restores.",
        "review_prompts": ["What is two-factor authentication?", "Why test a restore?"],
        "source_ids": ["cisa-best-practices", "nist-csf"],
    },
    "security-incident-response": {
        "level_goal": "Contain a lost device or broken account, report it and recover from backup.",
        "practice": "Write a one-page incident card with containment steps, contacts and backup location.",
        "check": "List the first three containment steps for a lost device.",
        "project": "Write and share a household lost-device and hacked-account plan.",
        "payoff": "You can respond calmly to a lost device or hacked account.",
        "review_prompts": ["What does containment mean in an incident?", "Whom do you report a suspected breach to?"],
        "source_ids": ["cisa-best-practices", "nist-csf"],
    },
    "survival-exposure-protection": {
        "level_goal": "Recognize early cold, heat and exhaustion signs and call for help for severe signs.",
        "practice": "Write an exposure card with early signs, first actions and emergency numbers.",
        "check": "Name the emergency signs that need an immediate call for help.",
        "project": "Build a small weather-protection card and add it to your household emergency kit.",
        "payoff": "You can spot exposure early, act and call for help for severe signs.",
        "review_prompts": ["What are early cold and heat signs?", "When do you call emergency services?"],
        "source_ids": ["nws-safety", "ready-kit", "cdc-preparedness"],
    },
    "survival-group-drill": {
        "level_goal": "Run a supervised daylight drill that practices stop, shelter, signal and check-in.",
        "practice": "Run a 15-minute daylight drill with a supervisor and a head count.",
        "check": "List the safety rules that keep a drill from becoming a real emergency.",
        "project": "Run one daylight lost-person drill and debrief one improvement.",
        "payoff": "You can lead a safe, supervised drill that practices the first survival steps.",
        "review_prompts": ["What rules keep a drill safe?", "What does the debrief fix?"],
        "source_ids": ["ready-plan", "nps-navigation", "cdc-preparedness"],
    },
    "mechanical-troubleshooting": {
        "level_goal": "Describe a symptom, check one cause at a time and stop for safety-critical faults.",
        "practice": "Write a symptom sheet and check one simple fault on a bicycle or hand tool.",
        "check": "Name three faults that always go to a qualified mechanic.",
        "project": "Diagnose one simple mechanical fault, record the evidence and write its stop list.",
        "payoff": "You can diagnose simple faults safely and know when to see a mechanic.",
        "review_prompts": ["Why check one cause at a time?", "Which faults need a qualified mechanic?"],
        "source_ids": ["osha-hand-tools", "cdc-niosh", "nhtsa-bicycles"],
    },
    "coding-local-automation": {
        "level_goal": "Write and test a small local script that handles one repeated chore safely.",
        "practice": "Automate one folder chore on dummy files with tests and a backup.",
        "check": "Show one edge-case test and explain the dry-run result.",
        "project": "Build a tested local automation, keep a backup and write a short usage note.",
        "payoff": "You can turn a repeated chore into a tested local script.",
        "review_prompts": ["Why test on dummy files first?", "What is a dry run?"],
        "source_ids": ["python-tutorial", "pro-git"],
    },
    "agriculture-seed-saving-records": {
        "level_goal": "Keep a season log and save seed from healthy open-pollinated plants.",
        "practice": "Start a season log, dry a seed sample and label it with crop, date and source.",
        "check": "Explain which plants are suitable for seed saving and why.",
        "project": "Keep a one-season bed log and store one labeled seed sample for next year.",
        "payoff": "You can record a garden season and save clean, labeled seed.",
        "review_prompts": ["What is open-pollinated seed?", "How should saved seed be stored?"],
        "source_ids": ["usda-nal", "usda-ars", "extension-cooperative"],
    },
}

EXTRA_LESSONS: Dict[str, Dict[str, Any]] = {
    "energy-charge-controller-fusing": {
        "story": "A small solar panel and a battery sit on the workbench with a loose controller. Before connecting anything, you want to know what each part does and where a beginner must stop.",
        "hook": "What protects a battery from a solar panel's changing voltage?",
        "objectives": [
            "Explain the job of a charge controller and a fuse.",
            "Choose a controller and fuse rated for the panel and battery.",
            "Name the point where a qualified installer must take over.",
        ],
        "steps": [
            _mc("For a small solar panel and battery, what is the main job of a charge controller?", ["Control charging so the battery is not overcharged or drained back into the panel", "Make electricity from sunlight", "Replace the need for a fuse"], "Control charging so the battery is not overcharged or drained back into the panel", "A controller manages the power flow between panel and battery, while the panel makes the power.", "Think about who manages the power between panel and battery."),
            _tf("A fuse on the battery wire is a backup safety part that opens the circuit when current is too high.", True, "A fuse is a deliberate weak point that melts or trips when current is too high, helping prevent overheating and fire.", "Think about what melts first in an overload."),
            _ord("Put these charge-controller steps in the safest order.", ["Read the panel and battery labels", "Choose a controller and fuse rated for them", "Wire while covered and unpowered, then check polarity"], "Knowing the voltage and current comes first, then choosing rated parts, then wiring only when covered and unpowered.", "Read labels before choosing parts."),
            _sc("A friend wants to connect solar panels to the house fuse box. What do you say?", "Stop; fixed building wiring, permits and grid connections need a qualified solar installer or electrician", "Go ahead with the largest fuse you can find", "Connect it live so you can watch the meter", "Fixed building wiring and any grid connection are work for a qualified installer with local permits.", "Choose the answer that keeps the work low-voltage or with a professional."),
        ],
        "order": ["Read the panel and battery labels", "Choose a controller and fuse rated for them", "Wire while covered and unpowered, then check polarity"],
        "final": _final("Your controller says 12V and the battery is 12V, but the panel is 24V. What is the safest choice?", "Do not connect them; choose matching rated parts or ask a qualified installer", "Connect them and hope the controller handles it", "Remove the fuse to lower the voltage", "Mismatched ratings can damage parts or start a fire; matching labels or asking a professional is the safe path."),
        "principles": ["Read ratings before wiring.", "Use a controller and fuse rated for the panel and battery.", "Stop at fixed wiring, permits or grid connections; call a qualified installer."],
    },
    "energy-power-audit": {
        "story": "The electricity bill feels high and someone suggests buying a big solar kit. A notebook and the appliance labels on the shelf give you a calmer place to start.",
        "hook": "How much energy does your home really use in one day?",
        "objectives": [
            "List loads and calculate daily watt-hours.",
            "Add a margin for weather and losses.",
            "Decide when a plan needs a qualified installer.",
        ],
        "steps": [
            _mc("What is the first step in an honest home power audit?", ["List each load with its watts and hours used per day", "Order the largest solar panel first", "Guess the monthly bill in watts"], "List each load with its watts and hours used per day", "Watts times hours gives watt-hours, the real daily demand a system must cover.", "Measure demand before shopping."),
            _tf("A power audit should add extra capacity for cloudy days and energy losses in wiring and charging.", True, "Weather and losses mean a system needs a margin above the bare daily total to work reliably.", "Think about cloudy weeks and losses."),
            _ord("Put these power-audit steps in order.", ["List appliances and daily watt-hours", "Add a margin for clouds and losses", "Compare the total with a safe plan or ask an installer"], "Demand comes first, then margin, then the safe decision about equipment or professional help.", "Measure before you size anything."),
            _sc("Your audit shows a fridge and freezer use most of the power. What is the safest next step?", "Plan a low-voltage learning project for small loads and ask a qualified installer for the fridge and home wiring", "Buy a small panel kit and wire it into the fridge circuit", "Run the fridge from an unfused battery", "Large appliances and home wiring need professional sizing and safe installation; beginners stay with small low-voltage practice.", "Keep home wiring and large loads with a professional."),
        ],
        "order": ["List appliances and daily watt-hours", "Add a margin for clouds and losses", "Compare the total with a safe plan or ask an installer"],
        "final": _final("A 10-watt light runs 2 hours a day and a 5-watt radio runs 4 hours a day. What daily total do you record?", "40 watt-hours per day (20 + 20)", "15 watt-hours per day", "200 watt-hours per day", "10W x 2h = 20Wh and 5W x 4h = 20Wh, so the daily total is 40 watt-hours."),
        "principles": ["Start with daily watt-hours, not shopping.", "Add a margin for clouds and losses.", "Keep fixed wiring and large loads with a qualified installer."],
    },
    "food-safe-handling": {
        "story": "Raw chicken, salad and leftovers share the kitchen counter before dinner. Four simple habits keep the meal safe.",
        "hook": "Which four steps do food-safety agencies say prevent most food poisoning at home?",
        "objectives": [
            "Name the four food-safety steps: clean, separate, cook, chill.",
            "Use a thermometer and the fridge temperature target.",
            "Know which food must be thrown out and when to get medical help.",
        ],
        "steps": [
            _mc("Which list matches the USDA food-safety steps?", ["Clean, separate, cook, chill", "Soak, freeze, taste, store", "Rinse, reheat, cool, freeze"], "Clean, separate, cook, chill", "USDA and FSIS teach these four steps: wash hands and surfaces, keep raw and ready food apart, cook to safe temperatures, and chill promptly.", "Pick the four words used by food-safety agencies."),
            _tf("You should wash raw chicken under the tap before cooking it.", False, "Washing raw chicken spreads germs around the sink and counters; cooking it to a safe temperature kills the germs instead.", "Think about splashes carrying germs."),
            _sc("You finish cutting raw chicken and reach for the salad. What should you do first?", "Wash hands with soap and water for at least 20 seconds and use a clean board", "Wipe hands on a cloth and keep chopping", "Rinse hands quickly with no soap", "CDC and USDA guidance says to wash hands for at least 20 seconds with soap and water; clean hands stop germs moving from raw food to salad.", "Choose the answer that cleans hands before touching ready food."),
            _ord("Put these food-safe steps in order for cooking raw meat.", ["Keep raw meat separate from ready-to-eat food", "Cook to a safe internal temperature with a thermometer", "Chill leftovers within 2 hours"], "Separate raw and ready food, cook to a safe temperature, then chill leftover food promptly.", "Keep raw and cooked apart before cooking."),
        ],
        "order": ["Keep raw meat separate from ready-to-eat food", "Cook to a safe internal temperature with a thermometer", "Chill leftovers within 2 hours"],
        "final": _final("Cooked rice sat on the counter for four hours at room temperature. What do you do?", "Throw it away; perishable food left out too long can make people sick", "Reheat it and eat it quickly", "Smell it and eat it if it seems fine", "USDA guidance says refrigerate perishables within 2 hours and discard food left out longer; harmful germs may not change smell or taste."),
        "principles": ["Clean hands and surfaces often.", "Keep raw food separate and cook to a safe temperature.", "Chill promptly and discard food left out too long."],
    },
    "food-storage-waste-audit": {
        "story": "Two shelves of cans, bags and jars need feeding a household for two weeks. A notebook and labels turn a messy shelf into a plan.",
        "hook": "How can two weeks of food planning cut waste and stress?",
        "objectives": [
            "Inventory stored food and mark the oldest safe items.",
            "Plan meals from what you have before buying more.",
            "Use a waste audit to find what spoils.",
        ],
        "steps": [
            _mc("What is the best first step for a two-week food plan?", ["List what is already stored and check dates and condition", "Buy two weeks of new food and ignore the shelf", "Move all old cans to the back"], "List what is already stored and check dates and condition", "An inventory shows what you have and what needs using first, before you spend or plan meals.", "Look at what you already own first."),
            _tf("Using the oldest safe food first is called first in, first out.", True, "First in, first out means older food is used before newer food so less spoils.", "Think about which item should leave the shelf first."),
            _ord("Put these storage-audit steps in order.", ["Check every item for damage and dates", "Move the oldest safe items to the front", "Plan meals and write what spoiled"], "Inspect first, rotate oldest to the front, then plan meals and record waste to improve next time.", "Check condition before rotating."),
            _sc("You find a swollen can at the back of the shelf. What do you do?", "Set it aside, do not eat it, and discard it safely", "Open it and smell it", "Put it in a meal because the date is recent", "Swollen, leaking or badly dented cans can contain dangerous germs or toxin; discard them without tasting.", "Choose the cautious answer for a damaged can."),
        ],
        "order": ["Check every item for damage and dates", "Move the oldest safe items to the front", "Plan meals and write what spoiled"],
        "final": _final("Your waste audit shows bread and fresh greens are thrown out every week. What is the best change?", "Plan smaller amounts of those foods and add a meal early in the week to use them", "Stop buying any vegetables", "Push fresh food to the back of the fridge", "The audit shows what spoils, so planning smaller amounts and using it earlier cuts waste safely."),
        "principles": ["Inventory first, then plan meals.", "Rotate oldest safe food to the front.", "Discard damaged cans and record waste to improve."],
    },
    "security-accounts-backups": {
        "story": "A laptop holds family photos, work notes and saved passwords. One reused password could open several accounts at once.",
        "hook": "What three habits protect accounts better than a single short password?",
        "objectives": [
            "Use a unique passphrase for each important account.",
            "Turn on two-factor authentication and store recovery codes offline.",
            "Make a backup and test that it restores.",
        ],
        "steps": [
            _mc("What makes an account password stronger?", ["A long, unique passphrase used only for that account", "Your birthday with a capital letter", "The same short password reused everywhere"], "A long, unique passphrase used only for that account", "Length and uniqueness matter: a reused password lets one break-in open many accounts.", "Choose the option that is long and used once."),
            _tf("Two-factor authentication adds a second proof, such as a code or security key, when you sign in.", True, "Two-factor authentication asks for two different proofs, so a stolen password alone is not enough.", "Think about a second lock on the same door."),
            _ord("Put these backup habits in order.", ["Choose the important folder", "Make a backup to a separate location", "Test a restore before you need it"], "Pick what matters, copy it to a separate place, then test that the copy actually restores.", "A backup is only proven after a test restore."),
            _sc("Your email offers two-factor authentication with recovery codes. Where should the codes go?", "Printed or stored offline in a private place, not in a shared chat", "Posted in a group chat for safekeeping", "Saved in a public note next to your password", "Recovery codes can bypass two-factor authentication, so keep them private and offline.", "Think about who could read a shared or public note."),
        ],
        "order": ["Choose the important folder", "Make a backup to a separate location", "Test a restore before you need it"],
        "final": _final("Your phone is lost and it holds your password manager. What is the best first move?", "Use another trusted device to change the main account passphrase and revoke sessions, then restore from backup", "Do nothing and hope the finder is honest", "Post your account details online to ask for help", "Revoking sessions and changing the passphrase limits access, and a tested backup gets you working again."),
        "principles": ["Use unique passphrases for important accounts.", "Turn on two-factor authentication and keep recovery codes offline.", "Make backups and test a restore."],
    },
    "security-incident-response": {
        "story": "A tablet with private notes is missing, and a bank warning says someone tried to sign in. A short written plan keeps the next hour calm.",
        "hook": "What should you do in the first minutes after losing a device or account?",
        "objectives": [
            "Contain the problem by locking or signing out accounts.",
            "Report to the service and local authorities.",
            "Recover from a tested backup and record lessons.",
        ],
        "steps": [
            _mc("What is the first goal of an incident plan after a device is lost?", ["Contain the problem: sign out sessions, change the passphrase and lock the device", "Post angry messages online", "Try to track down the thief alone"], "Contain the problem: sign out sessions, change the passphrase and lock the device", "Containment limits what the person who has the device or account can reach while you recover.", "Choose the step that locks the door first."),
            _tf("You should keep a record of what happened, when you noticed it and what you changed.", True, "A short timeline helps services and authorities help you and shows what still needs fixing.", "Think about what a support team will ask."),
            _ord("Put these incident steps in order.", ["Notice and write down what happened", "Contain the loss and report it", "Restore, check and record lessons"], "Write the problem down, contain and report it, then restore from backup and record what to improve.", "Understand before you act, then fix and review."),
            _sc("An unknown caller offers to recover your hacked account for a fee. What is the safe response?", "Refuse; contact the service directly and report the scam", "Pay them and share your recovery codes", "Let them connect to your laptop remotely", "Real services do not ask for recovery codes or remote access; use official support and report scams.", "Keep codes private and use official support."),
        ],
        "order": ["Notice and write down what happened", "Contain the loss and report it", "Restore, check and record lessons"],
        "final": _final("A work account was broken into during an authorized security test you ran last week. What is the right step?", "Stop testing, report the finding privately to the owner with clear steps to fix it, and help contain any harm", "Share the details publicly as proof", "Use the access to read private files", "Authorized testing ends with private, helpful reporting and containment, never with misuse of access."),
        "principles": ["Contain first, then report.", "Keep a clear timeline and keep codes private.", "Recover from backups and record lessons."],
    },
}

EXTRA_LESSONS.update({
    "survival-exposure-protection": {
        "story": "A hike runs long, the wind picks up and one person stops shivering and starts acting confused. The group needs to act early.",
        "hook": "What early signs mean cold or heat is becoming an emergency?",
        "objectives": [
            "Spot early cold, heat and exhaustion signs.",
            "Act early to warm, cool or rest the person.",
            "Call emergency services for confusion, fainting or severe signs.",
        ],
        "steps": [
            _sc("A friend becomes confused and clumsy in cold wind. What do you do?", "Treat it as an emergency: call local emergency services, get them out of the wind, remove wet clothing and warm gently", "Give them a hot drink and keep walking quickly", "Let them sleep while you set up camp", "Confusion and clumsiness in the cold can be serious hypothermia; call for help, shelter the person and warm them gently.", "Choose the answer that calls for help and warms gently."),
            _mc("Which action helps prevent heat exhaustion during hard work in hot weather?", ["Rest in shade, drink water regularly and avoid heavy work in the hottest part of the day", "Drink only when very thirsty and keep pushing", "Wear heavy dark clothing to block the sun"], "Rest in shade, drink water regularly and avoid heavy work in the hottest part of the day", "Heat builds when the body cannot cool itself; shade, fluids and lighter work lower the risk.", "Think about cooling the body and replacing lost water."),
            _tf("A person who faints or stops sweating in extreme heat should be treated as a medical emergency.", True, "Fainting or hot, dry skin in heat can be heat stroke, which is life-threatening; call emergency services at once.", "Think about the most serious heat illness."),
            _ord("Put these exposure response steps in order.", ["Move the person out of the weather", "Call local emergency services and follow dispatcher instructions", "Warm or cool gently and stay until help arrives"], "Move to safety, call for help, then give gentle first aid and stay with the person until professionals arrive.", "Protect before treating."),
        ],
        "order": ["Move the person out of the weather", "Call local emergency services and follow dispatcher instructions", "Warm or cool gently and stay until help arrives"],
        "final": _final("A walker is shivering hard and can still talk clearly in cold rain. What is the safest plan?", "Stop, get them out of wind and rain, replace wet clothes with dry layers and warm them gently; watch for worse signs", "Tell them to jog to the car", "Give them alcohol to warm up", "Early cold stress is much easier to treat: shelter from wind and rain, dry layers and gentle warmth, with help ready if signs worsen."),
        "principles": ["Act early on cold, heat and exhaustion signs.", "Move out of the weather and warm or cool gently.", "Call emergency services for confusion, fainting or severe signs."],
    },
    "survival-group-drill": {
        "story": "A local walking club wants to practice what to do if someone is missing in daylight. They pick a small park inside cell coverage with a supervisor and a count of everyone.",
        "hook": "How do you practice being lost without creating a real emergency?",
        "objectives": [
            "Plan a supervised daylight drill inside a safe known area.",
            "Practice stop, shelter, signal and check-in steps.",
            "Review what worked and what to change.",
        ],
        "steps": [
            _mc("Which rule makes a lost-person drill safe?", ["Daylight, a known enclosed area, a supervisor, a head count and a phone with signal", "Going at night into a forest to make it realistic", "Telling nobody so it feels real"], "Daylight, a known enclosed area, a supervisor, a head count and a phone with signal", "Safety margins keep practice safe: good light, known ground, supervision and a way to call for help.", "Choose the option that keeps the exercise inside safe limits."),
            _tf("A drill should stop at once if bad weather arrives, someone is hurt or a participant leaves the agreed area.", True, "A drill exists to build skill, not risk; stopping for real danger is always the right call.", "Think about when practice turns into a real emergency."),
            _ord("Put these lost-person drill steps in order.", ["Brief the group on the area and stop rules", "Practice stopping, sheltering and giving three short signals", "Head count, debrief and note what to improve"], "Brief first, practice the first safe actions, then gather everyone and review.", "Start with clear limits before practicing."),
            _sc("A participant hides outside the agreed area to make the drill harder. What do you do?", "Pause the drill, call everyone back and check the head count before continuing", "Keep playing to see what happens", "Let the group split up to search alone", "Leaving the agreed area turns practice into real risk; pause, check everyone and reset the limits.", "Choose the answer that restores safety first."),
        ],
        "order": ["Brief the group on the area and stop rules", "Practice stopping, sheltering and giving three short signals", "Head count, debrief and note what to improve"],
        "final": _final("During the drill, one person remembers to stay visible and signal, but nobody checks the head count. What is the best change?", "Assign a named head-count person and a check-in time before the next drill", "Drop the head count because signaling worked", "Make the area larger to add difficulty", "The debrief found a gap in the plan; a named checker and timed check-in close it before the next drill."),
        "principles": ["Keep drills daylight and supervised in a known area.", "Practice stop, shelter, signal and check-in.", "Always debrief and fix one gap."],
    },
    "mechanical-troubleshooting": {
        "story": "A bicycle makes a soft rubbing noise and a shelf bracket wobbles. You have a clean work light, basic hand tools and time to look before touching anything.",
        "hook": "How do you find one simple mechanical fault without guessing?",
        "objectives": [
            "Describe a symptom clearly before touching parts.",
            "Check one likely cause at a time with safe tools.",
            "Stop and see a mechanic for brakes, frames or steering.",
        ],
        "steps": [
            _mc("What is the first step when a bicycle makes a new rubbing noise?", ["Stop, secure the bike and find where the sound comes from by turning the wheel or pedals slowly", "Spray oil on every moving part", "Ride fast to see if it goes away"], "Stop, secure the bike and find where the sound comes from by turning the wheel or pedals slowly", "Locating the sound narrows the cause before you adjust anything.", "Listen and look before you change parts."),
            _tf("It is safe to keep riding a bicycle with a cracked frame or a loose wheel as long as it still rolls.", False, "A cracked frame or loose wheel can fail suddenly; stop riding and have a qualified mechanic check it.", "Think about a sudden failure while riding."),
            _ord("Put these diagnostic steps in order.", ["Describe the symptom and when it happens", "Check one likely cause at a time with eye protection", "Test gently and stop if anything feels unsafe"], "A clear symptom, one check at a time and a gentle test make diagnosis reliable and safe.", "Observe, check one thing, then test."),
            _sc("The wobble comes from a bolt that turns freely and looks stripped. What do you do?", "Stop, remove the damaged fastener and replace it with the correct size; use a qualified mechanic if the hole is damaged", "Use a longer wrench and force it tight", "Add glue and keep using the shelf", "A stripped fastener cannot hold safely; replacing it correctly fixes the joint, and damaged threads need expert help.", "Choose the answer that replaces the failed part."),
        ],
        "order": ["Describe the symptom and when it happens", "Check one likely cause at a time with eye protection", "Test gently and stop if anything feels unsafe"],
        "final": _final("A brake lever feels soft after you adjusted a loose bolt on the handlebar. What is the safest next step?", "Do not ride; take the bicycle to a qualified mechanic for the brake system", "Ride slowly and use the other brake only", "Tighten every bolt you can see", "Brakes are safety-critical; a qualified mechanic should check and repair them."),
        "principles": ["Describe the symptom before touching parts.", "Check one cause at a time with eye protection.", "Stop for brakes, cracked frames, steering or anything beyond basics."],
    },
    "coding-local-automation": {
        "story": "Every week you rename a folder of notes by hand and sometimes make a mistake. A tiny local script could do it the same way every time, if you test it first.",
        "hook": "What turns a quick script into a safe local automation you can trust?",
        "objectives": [
            "Break a repeated chore into small functions with clear input and output.",
            "Test normal and edge cases on dummy data.",
            "Keep a known-good copy and a short usage note.",
        ],
        "steps": [
            _mc("What is the safest way to start a local automation for renaming files?", ["Test the rename logic on a small copy of dummy files first", "Run it on your only folder immediately", "Hard-code every file name by hand forever"], "Test the rename logic on a small copy of dummy files first", "Testing on dummy files shows what the script does before it touches important files.", "Keep the real files safe while you test."),
            _tf("A good automation script should have a backup or a dry-run step before it changes important files.", True, "A dry run or backup makes a mistake easy to see and undo, especially for file changes.", "Think about how to undo a wrong rename."),
            _ord("Put these automation steps in order.", ["Write the task as input, action and output", "Test small functions on dummy data", "Review the diff, keep a backup and run it once"], "Clear design, small tests and a safe first run keep automation predictable.", "Design, test, then run with a backup."),
            _sc("Your automation script would rename every file in the folder. What is the safest first run?", "Run it in dry-run mode on dummy files, check the output, keep a backup and then run once on the real folder", "Run it on the real folder and undo any mistakes later", "Skip the backup because the script is short", "A dry run prints the planned actions so you can check them before real changes; a backup keeps mistakes easy to undo.", "Choose the answer that practices safely first."),
        ],
        "order": ["Write the task as input, action and output", "Test small functions on dummy data", "Review the diff, keep a backup and run it once"],
        "final": _final("Your script works on ten dummy files but fails on a file name with spaces. What is the best next step?", "Save the failing name as an edge-case test, fix the code and rerun all tests before using real files", "Ignore the edge case because most files work", "Delete the real files that have spaces", "Edge-case tests show exactly where the logic needs to change before it runs on real data."),
        "principles": ["Design input, action and output before coding.", "Test normal and edge cases on dummy data.", "Keep a backup and run once after review."],
    },
    "agriculture-seed-saving-records": {
        "story": "The garden season ends with a few healthy open-pollinated bean plants and a notebook of planting dates. Next year's garden can start smarter.",
        "hook": "What makes saved seed worth keeping for next season?",
        "objectives": [
            "Record planting, weather and yield notes for each bed.",
            "Save seed only from suitable healthy crops and label it.",
            "Use records to choose crop rotation and next steps.",
        ],
        "steps": [
            _mc("Which seed is the best choice to save for next year?", ["Seed from healthy, mature open-pollinated plants of the variety you want to keep", "Seed from the weakest plant with a disease", "Seed from a packet with no label"], "Seed from healthy, mature open-pollinated plants of the variety you want to keep", "Healthy mature open-pollinated plants pass on stable traits, while diseased plants can carry problems into next year.", "Pick healthy plants and stable varieties."),
            _tf("Seed should be fully dry and stored in a clean, labeled container in a cool, dry place.", True, "Dry seed stored cool and labeled keeps its viability and tells you what it is next season.", "Think about moisture, warmth and labels."),
            _ord("Put these seed-saving steps in order.", ["Choose healthy open-pollinated plants to keep", "Harvest and dry the seed fully", "Label with crop, date and source and store cool and dry"], "Select, dry and label before storage; each step prevents mold and mix-ups.", "Dry before you label and store."),
            _sc("A neighbor offers seed from a squash plant that had yellow mottled leaves. What do you do?", "Decline it; save seed only from healthy plants and follow local extension guidance", "Take it and mix it with your healthy seed", "Plant it close to next year's crop and hope", "Diseased plants can pass problems to seed; polite refusal protects next season's crop.", "Choose the healthy option."),
        ],
        "order": ["Choose healthy open-pollinated plants to keep", "Harvest and dry the seed fully", "Label with crop, date and source and store cool and dry"],
        "final": _final("Your log shows tomatoes planted in the same bed for three years had more leaf disease each year. What is the best plan for next season?", "Rotate plant families, add compost, keep notes on yields and save seed only from the healthiest plants", "Plant tomatoes in the same bed and change the notebook", "Throw away the log and start fresh with no records", "The records show a pattern; rotating families, improving soil and recording results address the cause."),
        "principles": ["Keep simple records every season.", "Save seed only from healthy open-pollinated crops.", "Dry, label and store seed cool and dry."],
    },
})

# ---LESSONS-3---


EXTRA_FIELD_TASKS: Dict[str, Dict[str, Any]] = {
    "energy-charge-controller-fusing": {
        "title": "Match a controller and fuse on paper",
        "steps": [
            "Read the labels on one small solar panel and one battery and write down their volts and amps.",
            "Pick a charge controller and fuse rated for those numbers from the product manuals, or ask an installer.",
            "Draw the simple low-voltage wiring plan with a fuse on the battery wire and mark where a professional is needed.",
        ],
        "tools": ["Notebook", "Pencil", "Product manuals or labels"],
    },
    "energy-power-audit": {
        "title": "Run a one-day load audit",
        "steps": [
            "List five appliances with their watts and hours used per day.",
            "Multiply watts by hours and add the results to get daily watt-hours.",
            "Mark which loads need a mains system and would require a qualified installer.",
        ],
        "tools": ["Notebook", "Calculator", "Appliance labels"],
    },
    "food-safe-handling": {
        "title": "Set up a four-step kitchen check",
        "steps": [
            "Wash hands for at least 20 seconds and write the four words clean, separate, cook, chill on a card.",
            "Place a fridge thermometer inside and adjust the fridge to 40 F (4 C) or below.",
            "Check one raw and one ready-to-eat food and list where each sits so they stay separate.",
        ],
        "tools": ["Soap and water", "Fridge thermometer", "Notebook"],
    },
    "food-storage-waste-audit": {
        "title": "Audit one pantry shelf for two weeks",
        "steps": [
            "List every item with its date and move the oldest safe items to the front.",
            "Write a three-meal plan using items already on the shelf before shopping.",
            "Start a waste note and record anything thrown out during the week.",
        ],
        "tools": ["Notebook", "Marker", "Labels"],
    },
    "security-accounts-backups": {
        "title": "Strengthen one account and test a backup",
        "steps": [
            "Change one important account to a unique long passphrase and turn on two-factor authentication.",
            "Print or write the recovery codes and store them in a private offline place.",
            "Back up one important folder and test opening a restored file.",
        ],
        "tools": ["Device or laptop", "Notebook", "Private storage for codes"],
    },
    "security-incident-response": {
        "title": "Write a one-page incident card",
        "steps": [
            "List the first three containment steps for a lost device: lock, sign out sessions, change passphrase.",
            "Write official service contacts and local police reporting steps.",
            "Add a line for where backups live and one lesson to review after any incident.",
        ],
        "tools": ["Index card", "Pen", "Notebook"],
    },
    "survival-exposure-protection": {
        "title": "Pack a weather exposure card",
        "steps": [
            "Write early signs of cold, heat and exhaustion in plain words.",
            "List the first actions: shelter from weather, remove wet clothes, warm or cool gently.",
            "Add local emergency numbers and a rule to call for help at once for confusion or fainting.",
        ],
        "tools": ["Index card", "Pen", "Emergency numbers"],
    },
    "survival-group-drill": {
        "title": "Run a 15-minute daylight drill",
        "steps": [
            "Mark a small known area, name a supervisor and count everyone before starting.",
            "Practice stopping, choosing shelter, giving three short signals and checking in on time.",
            "Gather everyone, check the count and fix one gap before the next drill.",
        ],
        "tools": ["Whistle", "Bright cloth", "Notebook"],
    },
    "mechanical-troubleshooting": {
        "title": "Find one fault with a symptom sheet",
        "steps": [
            "Write the exact symptom and when it happens on a bicycle or household tool.",
            "Secure the item, wear eye protection and check one likely cause at a time.",
            "Test gently and write a stop list of faults that need a qualified mechanic.",
        ],
        "tools": ["Eye protection", "Hand tools", "Notebook"],
    },
    "coding-local-automation": {
        "title": "Automate one folder chore on dummy files",
        "steps": [
            "Write the chore as input, action and output in one sentence.",
            "Make a small script with one function and test it on a folder of dummy files.",
            "Save a backup, add one edge-case test and write a two-line usage note.",
        ],
        "tools": ["Text editor", "Terminal or Python", "Backup folder"],
    },
    "agriculture-seed-saving-records": {
        "title": "Start a season log and dry a seed sample",
        "steps": [
            "Draw a simple bed map and record crop family, planting date and notes.",
            "Choose healthy open-pollinated plants, harvest mature seed and dry it fully.",
            "Label a clean container with crop, date and source and store it cool and dry.",
        ],
        "tools": ["Notebook", "Paper envelopes or jars", "Labels", "Pen"],
    },
}

EXTRA_GLOSSARY: List[Dict[str, str]] = [
    {"term": "charge controller", "definition": "A device that controls how a solar panel charges a battery and prevents the battery from draining back through the panel."},
    {"term": "watt-hour", "definition": "A unit of energy: one watt used for one hour. Watts times hours gives watt-hours."},
    {"term": "passphrase", "definition": "A long password made of several words or characters, used once for one account."},
    {"term": "incident", "definition": "A security event such as a lost device, stolen password or hacked account that needs a planned response."},
    {"term": "hypothermia", "definition": "A dangerous drop in body temperature that can cause shivering, confusion and clumsiness; call emergency services for severe signs."},
    {"term": "heat exhaustion", "definition": "A heat illness with weakness, heavy sweating and nausea; rest in shade, cool down and drink water, and get help if it worsens."},
    {"term": "open-pollinated", "definition": "A plant variety whose seed grows into plants like the parent when kept away from cross-pollination."},
    {"term": "dry run", "definition": "A test run that shows what a script would do without changing files."},
]

EXTRA_TOPIC_GLOSSARY: Dict[str, List[str]] = {
    "energy-charge-controller-fusing": ["charge controller", "fuse", "voltage"],
    "energy-power-audit": ["energy budget", "watt-hour", "photovoltaic"],
    "food-safe-handling": ["contamination", "sanitation", "clean water"],
    "food-storage-waste-audit": ["first in, first out", "botulism", "sanitation"],
    "security-accounts-backups": ["two-factor authentication", "backup", "encryption"],
    "security-incident-response": ["incident", "backup", "authorization"],
    "survival-exposure-protection": ["hypothermia", "heat exhaustion", "emergency number"],
    "survival-group-drill": ["signal", "emergency plan", "emergency number"],
    "mechanical-troubleshooting": ["troubleshooting", "personal protective equipment (PPE)", "torque"],
    "coding-local-automation": ["function", "edge case", "dry run"],
    "agriculture-seed-saving-records": ["open-pollinated", "crop rotation", "germination"],
}

# ---FIELD_TASKS-END---


# ---GLOSSARY---
