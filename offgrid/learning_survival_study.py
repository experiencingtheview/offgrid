"""Survival study guides, level self-tests and attachment helpers.

Each topic in the Survival domain gets one study guide with: objectives, a
plain-language explanation, defined key terms, active-recall questions with
answers, a scenario check, common mistakes, a one-page summary checklist, a
hands-on drill, spaced-review prompts, a payoff and provenance that points to
the verified source cards.

The guide is self-contained and offline: no model, account, key or network is
needed.  Every claim is traceable to a source card in ``learning_sources``.
Where sources differ (for example the exact wording of the rule of threes), the
guide says so and teaches the safer option.  Scope stays at recognition,
prevention and stabilization basics, with explicit stop-and-get-help lines.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Sequence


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
# Level 0 - First win
# ---------------------------------------------------------------------------
STUDY_GUIDES["survival-priorities"] = _g(
    0,
    [
        "Survival starts with a calm order of priorities. Check for immediate danger, then breathing and severe bleeding, then shelter and body heat, then water, then food. Call local emergency services for any real emergency.",
        "The 'rule of threes' is a memory aid for that order. Sources word it differently: the U.S. Air Force Arctic Survival School teaches 3 hours without shelter, 3 days without water and 3 weeks without food, while Oregon State Emergency Management adds 3 seconds without blood and 3 minutes without air. Treat the numbers as rough guideposts, not a countdown clock, and handle air and bleeding first.",
    ],
    [
        ("rule of threes", "A rough memory aid for survival priorities: air and severe bleeding, shelter and body heat, water, then food. Exact numbers differ between sources and are not a guarantee."),
        ("immediate danger", "Anything nearby that can hurt you right now, such as fire, traffic, falling limbs, deep water or live wires. Move away from it first."),
        ("shelter", "A dry place that blocks wind, rain, cold or heat and has fresh air."),
        ("stop rule", "A limit you set before you start: pause and get qualified help when you reach it."),
    ],
    [
        ("What comes before water and food in the survival priority order?", "Air, severe bleeding, and shelter and body heat come first. Water comes next, then food."),
        ("Is the rule of threes an exact countdown?", "No. It is a memory aid, and published versions differ. Use it to set priorities, not to delay action or take risks."),
        ("What is the first move when you notice danger nearby?", "Move away from the immediate danger to a safer spot, then stop and reassess."),
        ("When do you call local emergency services?", "For any real emergency: breathing trouble, serious bleeding, severe injury, fire, or a person who is not safe to move alone."),
    ],
    (
        "You are camping with friends and a branch cracks loudly overhead while the fire is smoking heavily. What do you do first?",
        "Move everyone away from the tree and smoke into the open, then check that everyone is safe and call for help if anyone is hurt or a fire is spreading.",
        "Priority one is getting out of immediate danger. Only after that do you check people, then sort out shelter, water and food.",
    ),
    [
        "Treating the rule of threes as a guarantee and waiting 'until the timer runs out' before acting.",
        "Focusing on food or gear first while a fire, traffic or breathing problem is still an immediate danger.",
        "Walking off at random when you are safe and should stay findable for rescuers.",
    ],
    [
        "Check for immediate danger before anything else.",
        "Check breathing and severe bleeding next; call emergency services for any real emergency.",
        "Protect against cold, wind and wet with shelter and clothing before worrying about water and food.",
        "Remember the rule of threes is a memory aid; published numbers differ.",
        "Stay put and signal when you are safe.",
    ],
)

STUDY_GUIDES["survival-first-five-minutes"] = _g(
    0,
    [
        "The first five minutes after a problem starts set the tone for the next hours. Use STOP: Stop, Think, Observe and Plan. Moving fast on a bad guess is how a small problem becomes a rescue.",
        "Check for immediate danger. Keep the group together and count heads. If you are lost and safe, stay where rescuers can find you, signal in short repeated bursts and call local emergency services with your location and situation. Move only to leave immediate danger such as fire, flood or falling limbs.",
    ],
    [
        ("STOP", "Stop, Think, Observe, Plan: a calm first routine to use when you realize you are lost or in trouble."),
        ("signal", "A clear sign that helps others find or hear you, such as a whistle, bright cloth or light."),
        ("headcount", "A quick count of every person in the group so no one is left behind."),
        ("route card", "A written trip plan with route, start point, vehicle location and return time, left with a trusted contact."),
    ],
    [
        ("What do the letters in STOP stand for?", "Stop, Think, Observe and Plan."),
        ("If you are lost and safe, why stay put?", "A moving target is harder for rescuers to find. Staying in one visible place helps them reach you sooner."),
        ("When should you break the stay-put rule?", "Only to move away from immediate danger such as fire, flood, falling limbs or an unsafe spot."),
        ("What should you tell the emergency dispatcher?", "Your location or best guess of it, how many people are with you, what happened, and any injuries or immediate dangers."),
    ],
    (
        "You realize you missed a trail junction and the forest looks unfamiliar. Nobody is hurt and the weather is calm. What do you do first?",
        "Stop, check that everyone is safe and together, stay at the junction and call or signal for help with your best location.",
        "You are safe and findable at a junction. Stopping, staying together and signaling beats walking in circles.",
    ),
    [
        "Walking faster or splitting up to 'cover ground' when it only makes the group harder to find.",
        "Leaving the group or your pack behind and wandering alone.",
        "Waiting silently when you could whistle, call for help or share your location.",
    ],
    [
        "When in trouble: Stop, Think, Observe, Plan.",
        "Move away from immediate danger only; otherwise stay findable.",
        "Keep the group together and count heads.",
        "Signal in short repeated bursts and call local emergency services.",
        "Share your location and situation clearly, then follow dispatcher instructions.",
    ],
)

STUDY_GUIDES["survival-signaling"] = _g(
    1,
    [
        "Signaling makes you easier to find from a distance. Useful signals are bright, high-contrast and repeated: a whistle, a mirror or phone flashlight, a bright jacket tied to a stick, or a pattern of three of anything.",
        "Stay in one visible, safe spot unless the spot itself is dangerous. Three short blasts, a pause, then repeat is a common whistle call for help. Do not climb cliffs or enter water to signal. Local emergency services are the first call when you have signal.",
    ],
    [
        ("signal", "A clear sign that helps others find or hear you, such as a whistle, bright cloth or light."),
        ("emergency number", "The phone number for local emergency services. Save it and check where you live or travel."),
        ("three of anything", "A repeated group of three (three whistle blasts, three flashes, three fires) that is widely used as a call for help."),
        ("stop rule", "A limit you set before you start: pause and get qualified help when you reach it."),
    ],
    [
        ("What is a common whistle call for help?", "Three short blasts, pause, then repeat."),
        ("Why signal in short repeated bursts instead of one long noise?", "Repeated bursts are easier to notice, locate and recognize as a person asking for help."),
        ("Is it worth climbing a cliff to signal?", "No. A fall is a worse emergency than a weak signal. Signal from safe ground."),
        ("What makes a visual signal easy to see?", "Contrast with the background, repeated movement or flashing, and placement where people can see it."),
    ],
    (
        "A helicopter passes in the distance while you wait at a safe clearing. What is the best way to signal?",
        "Use your brightest cloth, mirror or light to flash or wave from the clearing and stay in the open where you are visible.",
        "From the air, contrast and flashes are easier to spot than a small figure in shade. Stay safe in the clearing.",
    ),
    [
        "Climbing a cliff or wading into cold water to signal.",
        "Making one weak signal and then giving up instead of repeating.",
        "Wandering at random while a rescue team is searching the area you just left.",
    ],
    [
        "Pick a visible, safe spot and stay there.",
        "Carry a whistle; three short blasts, pause, repeat.",
        "Use contrast: bright cloth, a mirror or a light.",
        "Signal in short repeated bursts.",
        "Call local emergency services when you have signal and follow instructions.",
    ],
)

STUDY_GUIDES["survival-exposure-protection"] = _g(
    2,
    [
        "Exposure to cold, wind, wet and heat can become a medical emergency fast. Cold and wet clothes pull heat from your body, wind speeds that loss, and the ground drains warmth through the night.",
        "FEMA's three-layer rule is a wicking base layer, an insulating middle layer and a wind-and-rain outer layer. Stay dry, cover exposed skin, add insulation from the ground and recognize warning signs. Shivering with confusion, stumbling or drowsiness can be hypothermia: stop, warm the person, shelter from the weather and call emergency services. Do not give alcohol.",
    ],
    [
        ("hypothermia", "A dangerous drop in body temperature from cold, wind or wet clothes. Shivering, confusion, fumbling hands and drowsiness are warning signs. Call emergency services and warm the person."),
        ("layering", "Dressing in a wicking base layer, an insulating middle layer and a weather-blocking outer layer."),
        ("ground insulation", "A dry layer such as leaves, cardboard or a mat between your body and the ground to slow heat loss."),
        ("shelter", "A dry place that blocks wind, rain, cold or heat and has fresh air."),
    ],
    [
        ("What are the three layers in FEMA's cold-weather guidance?", "A wicking base layer next to the skin, an insulating middle layer and a wind-and-rain outer shell."),
        ("Why is wet cotton a poor cold-weather base layer?", "Cotton holds moisture and dries slowly, which pulls heat away from your body."),
        ("What warning signs may mean hypothermia?", "Shivering, confusion, fumbling hands, slurred speech, drowsiness or stumbling. Treat it as an emergency and call for help."),
        ("Why add insulation under you when sleeping outside?", "The ground pulls body heat away quickly. Dry leaves, cardboard or a mat slow that loss."),
    ],
    (
        "A teammate becomes quiet, clumsy and confused as wind and rain pick up. What do you do first?",
        "Stop the group, get them out of the wind and wet, replace wet layers with dry insulation and call emergency services.",
        "Confusion and clumsiness in cold, wet conditions are hypothermia signs. That is a medical emergency: shelter, warmth and a call for help.",
    ),
    [
        "Telling a cold, confused person to jog or push on to stay warm.",
        "Giving alcohol, which does not warm you and can make cold danger worse.",
        "Wearing one thick layer and ignoring wet base layers, wind or the cold ground.",
    ],
    [
        "Wear three layers: wicking base, insulating middle, weather shell.",
        "Keep spare socks, hat and gloves dry.",
        "Insulate from the ground.",
        "Watch for shivering plus confusion, stumbling or drowsiness: stop, warm up and call emergency services.",
        "Warm a cold person with dry layers, warm drinks and shelter, and keep combustion outdoors.",
    ],
)

STUDY_GUIDES["survival-group-drill"] = _g(
    3,
    [
        "A drill turns rules into habits. For a Survival group drill, pick a short safe scenario in a known place, such as a lost-person tabletop or a power-cut check, in daylight and with supervision.",
        "Run the first actions: stop, check danger, count heads, protect against weather, signal, and call or check in. Then debrief for five minutes and fix one gap. Record the gap and the date you will review it so the drill improves next time.",
    ],
    [
        ("drill", "A planned practice session in a safe setting that tests your actions before a real emergency."),
        ("debrief", "A short review after a drill: what went well, what slowed the group, and one gap to fix."),
        ("stop rule", "A limit you set before you start: pause and get qualified help when you reach it."),
        ("signal", "A clear sign that helps others find or hear you, such as a whistle, bright cloth or light."),
    ],
    [
        ("What makes a practice drill safe?", "Daylight, a known area, supervision, a phone with signal and an agreed stop signal. Stop at once for real danger or injury."),
        ("What five things belong in a drill debrief?", "What went well, what slowed the group, one gap, one fix, and the date of the next review."),
        ("Why practice the first five minutes instead of the whole drama?", "The first few calm actions set up success. Short, safe repetitions teach them better than a long risky stunt."),
        ("What should the group agree on before starting?", "The scenario, the boundaries, the stop signal, who is supervising and what to do if a real emergency happens."),
    ],
    (
        "Halfway through a tabletop drill, a real thunderstorm starts. What do you do first?",
        "Stop the drill, move everyone indoors or into a hard-topped vehicle, and wait at least 30 minutes after the last thunder before resuming.",
        "Real weather overrides practice. Thunder means shelter in a substantial building or hard-topped vehicle, then a 30-minute wait.",
    ),
    [
        "Running a drill in the dark or alone to make it feel realistic.",
        "Skipping the debrief, so the same gap shows up again next time.",
        "Letting a drill continue when real danger or injury appears.",
    ],
    [
        "Choose one short, safe scenario in a known area in daylight.",
        "Brief the group: scenario, limits, stop signal, supervisor.",
        "Practice the first actions with your kit.",
        "Debrief for five minutes and write one gap.",
        "Fix the gap and set a review date; stop at once for real danger.",
    ],
)

STUDY_GUIDES["survival-shelter-emergency"] = _g(
    1,
    [
        "Emergency shelter does three jobs: block wind and rain, keep you off the cold ground and let fresh air move. Pick high, level ground away from dead trees, leaning limbs and dry creek beds that can flood in rain.",
        "A tarp, plastic sheet, rope, dry leaves or cardboard can be enough. Keep it low to the wind, add insulation underneath you and leave a vent open. Never burn a fuel stove, charcoal or unvented heater inside a closed tent or snow shelter: carbon monoxide is invisible and can kill.",
    ],
    [
        ("shelter", "A dry place that protects you from wind, rain, cold or heat and has fresh air."),
        ("ground insulation", "A dry layer such as leaves, cardboard or a mat between your body and the ground to slow heat loss."),
        ("ventilation", "Fresh air movement that removes smoke, moisture or fumes."),
        ("carbon monoxide", "An invisible, odorless gas from burning fuel that can kill. Never run generators, grills or unvented stoves in a closed shelter."),
    ],
    [
        ("Where is safe ground for an emergency shelter?", "High, level ground clear of dead trees, leaning limbs and dry creek beds or gullies that can flood."),
        ("Why insulate between you and the ground?", "The ground pulls heat from your body quickly, even when the air is not very cold."),
        ("Why leave a vent open in a shelter?", "Fresh air movement lowers moisture and carbon monoxide risk. Never seal a shelter completely."),
        ("Is a small stove safe inside a closed tent?", "No. Fuel stoves make carbon monoxide. Keep combustion outside closed shelters."),
    ],
    (
        "Wind and rain hit while you are far from your car with a tarp, rope and dry leaves nearby. What is the best first plan?",
        "Pick high, level ground clear of dead limbs and gullies, set a low wind-blocked tarp shelter, put leaves under you and leave a vent open.",
        "Safe ground, weather protection, ground insulation and airflow cover the three jobs of an emergency shelter.",
    ),
    [
        "Camping in a dry creek bed or under a leaning dead tree.",
        "Sealing a shelter tight and lighting a stove inside for warmth.",
        "Lying directly on wet ground with no insulation under you.",
    ],
    [
        "Pick high, level ground away from dead limbs and gullies.",
        "Block wind and rain with a tarp, sheet or natural cover.",
        "Put dry insulation between you and the ground.",
        "Leave a vent open for fresh air.",
        "Keep combustion outside closed shelters; never burn fuel inside.",
    ],
)

STUDY_GUIDES["survival-water-finding"] = _g(
    1,
    [
        "Treat unknown water as unsafe until it is treated. Clear water can still carry germs, and boiling kills germs but does not remove fuel or chemicals. If water smells like fuel or chemicals, do not drink it: look for another source and follow local health advice.",
        "For clear water, CDC says bring it to a full rolling boil for 1 minute, or 3 minutes above 6,500 feet. Cloudy water can be strained through a clean cloth first. Store treated water in clean, covered, labeled containers and keep clean and dirty containers apart.",
    ],
    [
        ("rolling boil", "Water boiling hard with bubbles that cannot be stirred down. CDC says boil clear water 1 minute, or 3 minutes above 6,500 feet."),
        ("disinfection", "Killing most germs in clear water. It does not remove dirt, fuel or chemicals."),
        ("filtration", "Passing water through a material to remove particles. It may not remove germs or chemicals."),
        ("contamination", "Harmful germs, chemicals or dirt in water, food, soil or a wound."),
    ],
    [
        ("How long should clear water boil at normal elevation for emergency disinfection?", "A full rolling boil for 1 minute. Above 6,500 feet, boil for 3 minutes."),
        ("Does boiling water remove fuel or chemicals?", "No. Boiling kills germs but does not remove chemicals or fuel. Find another source."),
        ("What should you do with cloudy water before boiling?", "Strain it through a clean cloth, then boil the clear water."),
        ("How should treated water be stored?", "In clean, covered containers, labeled with the date, kept separate from dirty containers."),
    ],
    (
        "The only nearby water is cloudy and smells faintly of fuel. What is your first move?",
        "Do not drink it. Look for another source and follow local health department advice before using it.",
        "Boiling will not remove fuel. When water may be contaminated with chemicals, find a safer source and get official guidance.",
    ),
    [
        "Assuming clear water is safe without treatment.",
        "Boiling water with fuel or chemical contamination and drinking it.",
        "Storing treated water in an unwashed bottle or an old chemical container.",
    ],
    [
        "Treat unknown water as unsafe until treated.",
        "Strain cloudy water through a clean cloth first.",
        "Boil clear water at a full rolling boil for 1 minute (3 minutes above 6,500 feet).",
        "Find another source if water smells like fuel or chemicals; do not drink it.",
        "Store treated water covered and labeled in clean containers.",
    ],
)

# ---------------------------------------------------------------------------
# Level 1 - Beginner (continued)
# ---------------------------------------------------------------------------
STUDY_GUIDES["survival-fire-basics"] = _g(
    1,
    [
        "A campfire is useful only when it is legal and safe. Check local burn rules first, pick a spot at least 15 feet from tents and gear, clear a 10-foot area around the fire and keep it away from low branches. Never use flammable liquids to start it.",
        "Keep the fire small, keep water and a shovel ready, and never leave it unattended. To put it out, Smokey Bear's method is drown with water, stir the ashes, add more water and feel with the back of your hand. If it is too hot to touch, it is too hot to leave. Do not bury hot coals.",
    ],
    [
        ("campfire", "A small outdoor fire in a cleared, legal site that is watched until it is out cold."),
        ("clearance", "Open space kept around a fire or heater to prevent nearby items from catching fire."),
        ("fire extinguisher", "A tested device for small fires only, used when you know how and have a clear exit."),
        ("carbon monoxide", "An invisible, odorless gas from burning fuel that can kill. Never burn charcoal or fuel in a closed shelter."),
    ],
    [
        ("How far from tents and gear should a campfire be?", "At least 15 feet, with a 10-foot cleared area around the fire and water and a shovel ready."),
        ("What are the four steps to put out a campfire?", "Drown with water, stir the ashes, add more water, then feel with the back of your hand to check it is cold."),
        ("Should you use a flammable liquid to start a campfire?", "No. Smokey Bear and US Forest Service guidance says never use flammable liquids on a campfire."),
        ("What do you do with hot coals or embers?", "Do not bury them. Drown, stir and drown again until the ashes are cold to the touch."),
    ],
    (
        "The wind picks up while your small legal campfire is burning and you are ready to sleep. What do you do first?",
        "Stop adding wood, put the fire out with water, stir and add more water until it is cold to the touch, and do not leave until then.",
        "Wind spreads embers fast. A fire is safe to leave only when it is out cold. Never leave it burning while you sleep.",
    ),
    [
        "Leaving a campfire burning or smoldering while you sleep or walk away.",
        "Using gasoline or other flammable liquid to light it.",
        "Burying hot coals or checking heat with your palm instead of the back of your hand.",
        "Lighting a fire during a burn ban or in dry, windy conditions.",
    ],
    [
        "Check local burn rules and wind before lighting anything.",
        "Keep the fire at least 15 feet from tents and gear, with a 10-foot cleared area and no low branches.",
        "Keep the fire small, stay with it until it is out and cold, and never use flammable liquids or leave a fire unattended.",
        "Keep water and a shovel ready.",
        "Put it out cold: drown, stir, drown, feel with the back of your hand.",
    ],
)

STUDY_GUIDES["survival-clothing-layering"] = _g(
    1,
    [
        "Clothing is your first shelter. FEMA's three-layer rule: a wicking base layer such as wool or synthetic to move moisture, an insulating middle layer such as fleece to hold warmth, and an outer shell to block wind and rain.",
        "Wet clothes speed heat loss, especially cotton next to the skin. Carry spare dry socks, a hat and gloves and cover exposed skin. Shivering with confusion, stumbling or drowsiness can be hypothermia: stop, change into dry layers, shelter from the wind and wet, warm up and call emergency services. Do not give alcohol.",
    ],
    [
        ("layering", "Dressing in a wicking base layer, an insulating middle layer and a weather-blocking outer layer."),
        ("hypothermia", "A dangerous drop in body temperature from cold, wind or wet clothes. Shivering with confusion, stumbling or drowsiness are warning signs. Call emergency services and warm the person."),
        ("ground insulation", "A dry layer between your body and the ground to slow heat loss."),
        ("personal protective equipment (PPE)", "Gloves, hats, eye protection or other gear worn to lower a specific risk."),
    ],
    [
        ("What does each of the three layers do?", "The base wicks moisture away from the skin, the middle insulates to hold warmth, and the outer shell blocks wind and rain."),
        ("Why avoid cotton next to the skin in cold wet weather?", "Cotton holds moisture and dries slowly, pulling heat from your body. Use wool or synthetic base layers instead."),
        ("What is one sign that cold has become a medical emergency?", "Confusion, stumbling, slurred speech or unusual drowsiness, especially with shivering. Stop, warm the person and call emergency services."),
        ("Does alcohol warm a cold person?", "No. It does not warm you and can make cold danger worse. Use dry layers, shelter and warm drinks without alcohol if the person is fully alert."),
    ],
    (
        "You are caught in cold rain and your cotton shirt is soaked. What is the best first plan?",
        "Stop in a dry, wind-sheltered spot, change into dry layers, add insulation and your rain shell, and cover your head and hands.",
        "Wet cotton pulls heat from your body. Getting out of the weather and into dry layers is the fastest way to warm up.",
    ),
    [
        "Keeping wet cotton on and walking faster to stay warm.",
        "Skipping a hat, gloves or spare socks on cold outings.",
        "Giving alcohol to a cold person or telling a confused person to jog.",
    ],
    [
        "Wear a wicking base, insulating middle and weather shell.",
        "Keep spare dry socks, hat and gloves in your pack.",
        "Change out of wet clothes early.",
        "Cover exposed skin.",
        "Treat shivering with confusion or stumbling as an emergency: stop, warm up and call for help. No alcohol.",
    ],
)

STUDY_GUIDES["survival-tools-knife-safety"] = _g(
    1,
    [
        "A knife is a useful tool only when it is in good condition and used safely. Inspect the handle, lock and blade before use: a cracked handle, loose lock or damaged blade means stop and repair or replace it.",
        "Keep the edge moving away from your body and hands, cut with steady controlled force and never pull the blade toward yourself. Close and sheath the knife before walking, climbing or putting it away. Clean and dry it after use and follow local laws on carrying knives.",
    ],
    [
        ("sheath", "A cover that holds and protects a knife blade when the knife is not in use."),
        ("personal protective equipment (PPE)", "Gloves, eye protection or other gear worn to lower a specific risk."),
        ("guarding", "A physical cover or shield that keeps hands away from moving or sharp parts."),
        ("stop rule", "A limit you set before you start: pause and get qualified help when you reach it."),
    ],
    [
        ("Which way should the blade point when cutting?", "Away from your body and hands, with steady controlled force."),
        ("What should you check before using a folding knife?", "The handle for cracks, the lock for security and the blade for damage or looseness."),
        ("What do you do with a knife while walking or climbing?", "Close it and put it in its sheath or holder."),
        ("Why does a sharp knife cut more safely than a dull one?", "A dull blade needs more force and can slip suddenly. A sharp blade cuts with less force and better control."),
    ],
    (
        "The handle on an old camping knife is cracked and the blade wobbles. What is the safest choice?",
        "Do not use it. Retire it or have it repaired safely before use.",
        "A loose handle can let the blade fold onto your fingers. Stop and fix or replace the tool.",
    ),
    [
        "Using a knife with a loose lock or cracked handle and hoping for the best.",
        "Cutting toward your hand or chest to get more force.",
        "Walking, running or climbing with an open blade in your pocket or hand.",
    ],
    [
        "Inspect the handle, lock and blade before every use.",
        "Cut away from your body and keep hands clear of the edge.",
        "Check that the knife is sharp, locked and undamaged before use; replace or repair damaged or loose knives.",
        "Close and sheath the knife before moving or storing.",
        "Clean, dry and store it, and follow local knife laws.",
    ],
)

# ---------------------------------------------------------------------------
# Level 2 - Intermediate
# ---------------------------------------------------------------------------
STUDY_GUIDES["survival-navigation-route"] = _g(
    2,
    [
        "Good navigation starts before you leave. Leave a route card with a trusted contact: route, start point, vehicle location and planned return time. Carry a local paper map and compass, because phone batteries and signal can fail.",
        "Orient the map, set a bearing, pick a landmark and check your distance as you go. If you cannot confirm where you are, stop and stay visible, call or signal for help and wait. Retrace your steps only when you are sure of them, and never cross fast water to reach a ridge.",
    ],
    [
        ("route card", "A written trip plan with route, start point, vehicle location and return time, left with a trusted contact."),
        ("compass bearing", "The direction to a landmark measured in degrees from north."),
        ("topographic map", "A map whose contour lines show hills, valleys and elevation."),
        ("declination", "The angle between magnetic north on a compass and true north on a map."),
    ],
    [
        ("What belongs on a route card?", "Your route, start point, vehicle location, who is with you and your planned return time."),
        ("What are the steps for following a bearing?", "Orient the map and mark your start, set the bearing, find a landmark in that direction, then walk and check distance and the next landmark."),
        ("When should you retrace your steps?", "Only when you are sure of the route and it is safe. Otherwise stay visible and call or signal for help."),
        ("Why carry a paper map and compass?", "Phones can lose signal or battery. A paper map and compass work without either."),
    ],
    (
        "The trail splits, fog is rising and you cannot match any landmark to your map. What is the safest choice?",
        "Stop in a safe, visible place, call or signal for help and wait for rescuers.",
        "When you cannot confirm your position, guessing adds danger. Staying visible and signaling makes you easier to find.",
    ),
    [
        "Leaving without telling anyone your route and return time.",
        "Walking downhill off-trail or crossing a fast stream to 'find a road'.",
        "Trusting a phone alone and carrying no paper map or compass.",
    ],
    [
        "Leave a route card with a trusted contact before every trip.",
        "Carry a local paper map and compass and know how to orient them.",
        "Set a bearing, pick landmarks and check distance as you walk.",
        "If you cannot confirm your position, stop, stay visible and signal for help.",
        "Retrace your steps only when you are sure they are safe.",
    ],
)

STUDY_GUIDES["survival-weather-awareness"] = _g(
    2,
    [
        "Weather awareness means checking the official forecast and warnings before you leave, then watching the sky and wind while you are out. Set a turn-back time and pick a shelter option on the route before you go.",
        "For lightning, the National Weather Service rule is: when thunder roars, go indoors. A substantial building or a hard-topped vehicle with windows up is safe; no place outside is. Wait at least 30 minutes after the last thunder before going back out. Never walk or drive through flood water.",
    ],
    [
        ("forecast", "An official prediction from a weather service, with warnings and confidence."),
        ("turn-back time", "A planned time to stop and head back so you reach safety before dark or bad weather."),
        ("flood water", "Water covering land or roads after heavy rain or a flood. Never walk or drive through it."),
        ("barometric pressure", "Air pressure. A falling trend often goes with approaching bad weather."),
    ],
    [
        ("What is safe during a thunderstorm?", "A substantial building or a hard-topped vehicle with windows up. No place outside is safe."),
        ("How long after the last thunder should you wait before going outside?", "At least 30 minutes after the last sound of thunder."),
        ("What do you do when a road is covered by flood water?", "Turn around and find a higher, safer route. Never drive or walk through it."),
        ("What two things do you plan before a weather-exposed outing?", "A turn-back time and a safe shelter option along the route."),
    ],
    (
        "Thunder begins while you are on an open ridge with a hard-topped car a few minutes away. What do you do first?",
        "Move quickly down to the car, get inside, roll up the windows and stay until 30 minutes after the last thunder.",
        "Open high ground and tall trees raise lightning risk. A hard-topped vehicle is safe, and the 30-minute rule applies after the last thunder.",
    ),
    [
        "Sheltering under an isolated tall tree or an open picnic shelter during thunder.",
        "Going back out as soon as the rain stops instead of waiting 30 minutes after the last thunder.",
        "Driving or walking through flood water to save time.",
    ],
    [
        "Check the official forecast and warnings before leaving.",
        "Set a turn-back time and pick a shelter option on the route.",
        "When thunder roars, go indoors or into a hard-topped vehicle.",
        "Wait at least 30 minutes after the last thunder before going outside.",
        "Turn around at flood water and move to higher ground; never walk or drive through it.",
    ],
)

STUDY_GUIDES["survival-food-foraging-limits"] = _g(
    2,
    [
        "In a short emergency, food comes after air, shelter and water. Most people can miss a few meals, so do not take risks to find food. Use shelf-stable food you already know your household can eat.",
        "Cook outdoors with a fuel stove, use a manual can opener, keep raw and cooked food apart and follow food-safety basics. Wild plants, berries and mushrooms are the wrong place to start: USDA FSIS and university extension services warn that poisonous look-alikes are common and phone apps are not reliable enough to keep you safe. Never eat wild food unless a local expert identifies it.",
    ],
    [
        ("wild food", "Plants, berries or mushrooms growing freely outdoors. Do not eat them unless a local expert identifies them."),
        ("contamination", "Harmful germs, chemicals or dirt in food or water."),
        ("sanitation", "Keeping hands, tools and surfaces clean to reduce the spread of germs."),
        ("first in, first out", "Using the oldest safe food first so nothing sits too long."),
    ],
    [
        ("Where does food rank in a short emergency?", "After air, shelter and water. Do not take risks to find food."),
        ("What is the safe rule for wild mushrooms and plants?", "Do not eat them unless a local expert identifies them. Poisonous look-alikes are common and apps are not reliable."),
        ("Does cooking always make a wild mushroom safe?", "No. Some toxins survive cooking and look-alikes can be deadly. Never test wild food on yourself."),
        ("What do you do if someone gets sick after eating a wild plant or mushroom?", "Call poison control or local emergency services right away and follow their instructions."),
    ],
    (
        "Day two without power, and a neighbor offers wild berries picked beside a road. What is your best response?",
        "Thank them but do not eat them without certain expert identification, and use your own stored food instead.",
        "Wild plants have toxic look-alikes and roadside plants may carry chemicals. Use stored food you trust.",
    ),
    [
        "Eating wild plants, berries or mushrooms based on an app or a quick guess.",
        "Testing unknown wild food on yourself, a child or a pet.",
        "Cooking with a fuel stove inside a closed tent or storing food where animals can reach it.",
    ],
    [
        "Keep shelf-stable food your household already eats.",
        "Cook outdoors with a fuel stove and keep raw and cooked food apart.",
        "Eat wild plants or mushrooms only after a local expert identifies them; otherwise eat stored food.",
        "Call poison control or emergency services if someone eats a suspect plant or mushroom.",
        "Use the oldest safe food first and replace expired items.",
    ],
)

STUDY_GUIDES["survival-hygiene-sanitation"] = _g(
    2,
    [
        "Keeping clean prevents illness when you are away from taps and clinics. Wash hands with soap and water for at least 20 seconds, or use an alcohol-based hand sanitizer when water is not available. Keep clean and dirty items apart and pack out trash.",
        "For human waste, use a toilet if there is one. Otherwise, where local rules allow, dig a cathole 6 to 8 inches deep and at least 200 feet from water, camp and trails, then cover it. Pack out toilet paper and trash when possible. Wash dishes and yourself at least 200 feet from any water source, and store food so animals cannot reach it.",
    ],
    [
        ("cathole", "A small hole 6 to 8 inches deep and at least 200 feet from water, camp and trails, used to bury human waste where local rules allow it."),
        ("sanitation", "Keeping hands, tools and surfaces clean to reduce the spread of germs."),
        ("contamination", "Harmful germs, chemicals or dirt in water, food or a wound."),
        ("disinfection", "Killing most germs on a clean surface or in clear water."),
    ],
    [
        ("How long should you wash your hands with soap and water?", "At least 20 seconds."),
        ("How deep is a cathole and how far from water, camp and trails?", "6 to 8 inches deep and at least 200 feet from water, camp and trails."),
        ("Where should you wash dishes when camping?", "At least 200 feet from any water source, using a small amount of soap, straining and scattering the water."),
        ("What should you do with toilet paper and trash where it is allowed to pack them out?", "Pack them out in sealable bags. Do not leave them in a pile or burn them where it is not allowed."),
    ],
    (
        "Camp is small, a stream is close and you need a bathroom plan. What is the best choice?",
        "Use a toilet if nearby. Otherwise pack out waste or dig a cathole 200 feet from water, camp and trails, bury it 6 to 8 inches deep and pack out trash.",
        "Distance from water, proper burial or pack-out, and packing out trash prevent pollution and illness.",
    ),
    [
        "Digging a cathole close to the stream or beside the tent for convenience.",
        "Washing dishes or hands directly in a lake or stream with soap.",
        "Leaving food and trash out where animals can reach it.",
    ],
    [
        "Wash hands for at least 20 seconds or use hand sanitizer.",
        "Use a toilet if available; otherwise pack out waste or dig a cathole 6 to 8 inches deep.",
        "Keep waste and dishwater at least 200 feet from water, camp and trails.",
        "Pack out toilet paper and trash where possible.",
        "Store food so animals cannot reach it.",
    ],
)

STUDY_GUIDES["survival-first-aid-response"] = _g(
    2,
    [
        "In a first aid emergency: make sure the scene is safe for you, call local emergency services and follow the dispatcher's instructions, then give basic care while help is on the way. This guide teaches recognition and stabilization only, not advanced medical procedures.",
        "For serious bleeding, press firmly on the wound with a clean cloth or dressing and your hand, using a barrier such as gloves if you have one. Keep the person calm and warm. If someone is not responding normally or has trouble breathing, call emergency services at once. Take a certified local first aid course to build real skill.",
    ],
    [
        ("direct pressure", "Pressing firmly on a bleeding wound with a clean cloth and your hand to slow the bleeding."),
        ("emergency number", "The phone number for local emergency services. Save it and check it works where you are."),
        ("first aid kit", "A stocked pouch of gloves, dressings, clean cloths and basic supplies for small injuries."),
        ("personal protective equipment (PPE)", "Gloves, eye protection or other gear worn to lower a specific risk, such as contact with blood."),
    ],
    [
        ("What are the first three actions for a bleeding injury?", "Check that the scene is safe, call emergency services and follow the dispatcher, and press firmly on the wound with a barrier."),
        ("What is direct pressure?", "Pressing firmly on a bleeding wound with a clean cloth or dressing and your hand."),
        ("When is trouble breathing or unusual sleepiness an emergency?", "Always. Call emergency services at once and follow their instructions."),
        ("Should you use stream water on a deep wound?", "No. Use clean water or a clean dressing and get medical help; stream water can add germs."),
    ],
    (
        "A friend trips and blood is soaking through a sleeve. What do you do first?",
        "Check the scene is safe, call emergency services, then press firmly on the wound with a clean barrier and keep them calm and warm.",
        "Scene safety, calling for help and firm direct pressure come first. Follow the dispatcher until help arrives.",
    ),
    [
        "Rushing in before checking that the scene is safe for you.",
        "Waiting to call for help when someone has trouble breathing or is not responding normally.",
        "Trying advanced medical procedures instead of calling for help and following dispatcher instructions.",
    ],
    [
        "Check the scene is safe before helping.",
        "Call local emergency services and follow the dispatcher's instructions.",
        "Use firm direct pressure with a barrier on serious bleeding.",
        "Keep the person calm and warm.",
        "Know your limits: this is basic stabilization only, so get qualified help and take a certified course.",
    ],
)

STUDY_GUIDES["survival-vehicle-breakdown"] = _g(
    2,
    [
        "If your vehicle breaks down, get it as far off the road as is safe, turn on hazard lights and call for help with your location. In snow or extreme weather, stay with the vehicle unless you can see a safe building close by: walking in wind-driven snow causes disorientation and cold quickly.",
        "If you run the engine for warmth, NWS guidance is short bursts of about 10 minutes per hour, a window cracked for fresh air and the exhaust pipe cleared of snow. Carbon monoxide is invisible and odorless. Keep blankets, warm clothes, water, snacks, a flashlight and a charger in the vehicle.",
    ],
    [
        ("carbon monoxide", "An invisible, odorless gas from burning fuel that can kill. Clear the exhaust pipe and never run the engine in a closed space."),
        ("vehicle emergency kit", "Supplies kept in a vehicle such as a blanket, water, snacks, flashlight, phone charger and reflective triangle."),
        ("hypothermia", "A dangerous drop in body temperature. Shivering with confusion, stumbling or drowsiness is an emergency; call emergency services."),
        ("signal", "A clear sign that helps others find you, such as hazard lights, a reflective triangle or a bright cloth."),
    ],
    [
        ("When is it safer to stay in the vehicle than walk for help?", "In snow, extreme weather or low visibility, or whenever you cannot see a safe building close by. Stay with the vehicle."),
        ("How should you run the engine for warmth in snow?", "About 10 minutes per hour, with a window cracked open and the exhaust pipe cleared of snow."),
        ("Why is clearing the exhaust pipe important?", "A blocked exhaust can push carbon monoxide into the vehicle, where it can kill without warning."),
        ("What should you do first after pulling off the road?", "Turn on hazard lights, get as far off the roadway as is safe and call for help with your location."),
    ],
    (
        "Your car breaks down on a remote snowy road with no building in sight. What is your first plan?",
        "Stay in the vehicle, turn on hazard lights, call for help with your location, and if you run the engine use short bursts with a cracked window and a clear exhaust.",
        "NWS and Ready.gov say stay with the vehicle when stranded in snow. Short engine bursts, fresh air and a clear exhaust prevent carbon monoxide poisoning.",
    ),
    [
        "Walking down a snowy road to look for a gas station when no safe building is visible.",
        "Running the engine all night with the windows shut and snow packed around the exhaust.",
        "Standing beside traffic on the road shoulder to wave for help.",
    ],
    [
        "Pull as far off the road as safe and turn on hazard lights.",
        "Call for help and share your location.",
        "Stay with the vehicle in snow or extreme weather unless a safe building is close and visible.",
        "Run the engine only in short bursts with a window cracked and the exhaust clear of snow.",
        "Use blankets, layers, water and snacks from your vehicle kit.",
    ],
)

# ---------------------------------------------------------------------------
# Level 3 - Advanced / Well-versed
# ---------------------------------------------------------------------------
STUDY_GUIDES["survival-kits-and-checklists"] = _g(
    3,
    [
        "Kits turn plans into action. Build three: a home kit for outages, a vehicle kit for breakdowns and a go-bag you can carry if you must leave quickly. Ready.gov recommends water, food, a flashlight, a battery or hand-crank radio, first aid supplies, medicines, documents and chargers.",
        "Store at least one gallon of water per person per day for several days for drinking and sanitation. Rethink your needs at least once a year, replace expired items and throw out cans that are swollen, dented or corroded. Print one checklist for each kit so you can review it without power or internet.",
    ],
    [
        ("go-bag", "A small packed bag of emergency supplies you can grab and carry when you must leave quickly."),
        ("vehicle emergency kit", "Supplies kept in a vehicle such as a blanket, water, snacks, flashlight, phone charger and reflective triangle."),
        ("emergency plan", "A written list of contacts, meeting places, needs and first steps for an emergency."),
        ("clean water", "Water that is safe to drink. Clear water can still carry germs, so treat unknown water."),
    ],
    [
        ("How much water does Ready.gov advise storing per person per day?", "At least one gallon per person per day for several days, for drinking and sanitation."),
        ("How often should kits be reviewed?", "At least once a year, and whenever your household needs change. Replace expired food and medicine."),
        ("What do you do with a swollen, dented or corroded can?", "Throw it out and replace it with a safe one."),
        ("What three kits should a household prepare?", "A home kit, a vehicle kit and a go-bag you can carry."),
    ],
    (
        "A storm may cut power for several days and you have one evening to prepare. What is your best plan?",
        "Fill water containers, check food, lights, radio, medicines and first aid for home, vehicle and go-bag, and print one checklist for each.",
        "Water, food, light, radio, medicines and first aid across home, vehicle and go-bag cover the likely outage, and a printed checklist keeps the kit usable.",
    ),
    [
        "Storing a kit and never checking dates or batteries again.",
        "Skipping water or storing less than one gallon per person per day.",
        "Keeping only digital checklists that fail when power or internet is out.",
    ],
    [
        "Keep at least one gallon of water per person per day for several days.",
        "Stock food, light, radio, first aid, medicines, documents and chargers in home, vehicle and go-bag kits.",
        "Keep a manual can opener, cash and printed contacts.",
        "Throw out swollen, dented or corroded cans.",
        "Review kits at least once a year, replace expired items and update the printed checklist.",
    ],
)

STUDY_GUIDES["survival-vehicle-rv-safety"] = _g(
    3,
    [
        "Vehicles and RVs have fuel and exhaust risks that a house does not. Carbon monoxide is invisible and odorless. Never run a generator, charcoal grill or unvented fuel heater inside a vehicle, RV or tent. Keep vents clear, install a carbon monoxide alarm and test it.",
        "If the CO alarm sounds, get everyone outside into fresh air and call emergency services; do not search for the leak and do not re-enter until responders give permission. If you smell propane (often a rotten-egg odor), avoid flames, sparks, switches and phones, get everyone out and call the propane supplier or your local emergency number (911 in the U.S.) from a safe distance. Shut the tank valve only if it is safe to do so.",
    ],
    [
        ("carbon monoxide alarm", "A device that sounds when carbon monoxide gas is present. Get outside to fresh air, call emergency services and do not re-enter until responders say it is safe."),
        ("propane leak", "Escaping propane gas, often marked by a rotten-egg odor. Avoid sparks or switches, get everyone out and call from a safe distance."),
        ("carbon monoxide", "An invisible, odorless gas from burning fuel that can kill. Never run generators, grills or unvented heaters in enclosed spaces."),
        ("ventilation", "Fresh air movement that removes fumes and moisture. Keep RV vents clear."),
    ],
    [
        ("What should you do when a CO alarm sounds?", "Get everyone outside into fresh air, call emergency services and do not re-enter until responders say it is safe."),
        ("What should you never run inside a vehicle or RV?", "Generators, charcoal grills or unvented fuel heaters."),
        ("What should you do first if you smell propane inside an RV?", "Do not touch switches or phones. Get everyone outside, then call the propane supplier or your local emergency number (911 in the U.S.) from a safe distance."),
        ("Should you search for a propane leak yourself?", "No. Leave without creating a spark and call from a safe distance. Shut the tank valve only if it is safe to do so."),
    ],
    (
        "The CO alarm wakes you in the campervan at night. What is your first move?",
        "Get everyone outside into fresh air, call emergency services and do not re-enter until responders say it is safe.",
        "CPSC says treat a CO alarm as a deadly warning: get outside to fresh air, call for help and stay out until told it is safe.",
    ),
    [
        "Opening windows and searching for the leak while the CO alarm is sounding.",
        "Turning on lights, using a phone or striking a flame after smelling propane.",
        "Running a generator, grill or unvented heater inside an enclosed RV or vehicle.",
    ],
    [
        "Keep fuel-burning heaters, generators and grills outside the vehicle or RV; use safe heating and a working CO alarm inside.",
        "Install and test a carbon monoxide alarm and keep vents clear.",
        "CO alarm: get everyone outside to fresh air, call emergency services, no re-entry until responders say so.",
        "Propane smell: no flames, sparks, switches or phones; get everyone out.",
        "Call the propane supplier or your local emergency number (911 in the U.S.) from a safe distance; shut the tank only if safe.",
    ],
)

STUDY_GUIDES["survival-study-capstone"] = _g(
    3,
    [
        "The capstone proves your Survival skill with one calm, safe drill and a short teach-back. Review the priority order and the rule of threes: air and severe bleeding first, then shelter and body heat, then water, then food. Remember the published numbers are rough guideposts, not a countdown.",
        "Pick one safe scenario in daylight with supervision, use your kit and practice the first actions. Debrief for five minutes, fix one gap and record the review date. Then teach one survival rule to a friend in plain words, including when to stop and call for qualified help.",
    ],
    [
        ("drill", "A planned practice session in a safe setting that tests your actions before a real emergency."),
        ("rule of threes", "A rough memory aid for priorities: air and severe bleeding, shelter and body heat, water, then food. Published numbers differ."),
        ("emergency plan", "A written list of contacts, meeting places, needs and first steps for an emergency."),
        ("emergency number", "The phone number for local emergency services. Save it and check it works where you are."),
    ],
    [
        ("What is the priority order the rule of threes teaches?", "Air and severe bleeding, then shelter and body heat, then water, then food."),
        ("What makes a capstone drill safe?", "Daylight, a known area, supervision, a phone with signal and an agreed stop signal. Stop for real danger or injury."),
        ("What belongs in a debrief?", "What went well, what slowed the group, one gap, one fix and a review date."),
        ("What should a teach-back include?", "The main idea in plain words, one safe action and when to stop and call for qualified help."),
    ],
    (
        "During a home readiness drill you find the emergency light has dead batteries. What is your best next step?",
        "Replace the batteries, write the date on your checklist and set a review reminder.",
        "A drill exists to find gaps. Fixing the gap and recording the review date means the kit works next time.",
    ),
    [
        "Reading the guide aloud instead of practicing the actions.",
        "Trying to make a drill realistic by hiding alone in a forest or skipping safety limits.",
        "Debriefing without writing down or fixing a single gap.",
    ],
    [
        "Priorities: air and severe bleeding, shelter and body heat, water, food.",
        "Run drills in daylight, supervised, in a known area; stop for real danger.",
        "Debrief, fix one gap and set a review date.",
        "Teach one survival rule back in plain words.",
        "Know when to stop and get qualified help or call emergency services.",
    ],
)


# ---------------------------------------------------------------------------
# Level self-tests (end of each ladder level)
# ---------------------------------------------------------------------------
LEVEL_SELF_TESTS: Dict[int, Dict[str, Any]] = {
    0: {
        "level": 0,
        "title": "Level 0 self-test: first five minutes and priorities",
        "topics": ["survival-priorities", "survival-first-five-minutes"],
        "questions": _qa([
            ("What is the first thing to check when trouble starts?", "Immediate danger to you and the group. Move away from it if needed, then reassess."),
            ("What does STOP stand for?", "Stop, Think, Observe, Plan."),
            ("What order does the rule of threes point to?", "Air and severe bleeding, then shelter and body heat, then water, then food. The numbers are rough guideposts."),
            ("When you are lost and safe, what do you do?", "Stay put, keep the group together, signal in short repeated bursts and call local emergency services with your location."),
            ("When should you move instead of staying put?", "Only to leave immediate danger such as fire, flood or falling limbs."),
        ]),
        "task": "Show a friend your first-five-minutes card, give three short whistle blasts, and name the priority order without looking.",
        "payoff": "You can now stop a stressful moment, check danger and choose the safest first step.",
    },
    1: {
        "level": 1,
        "title": "Level 1 self-test: shelter, water, fire, clothing and tools",
        "topics": [
            "survival-signaling",
            "survival-shelter-emergency",
            "survival-water-finding",
            "survival-fire-basics",
            "survival-clothing-layering",
            "survival-tools-knife-safety",
        ],
        "questions": _qa([
            ("Where is safe ground for an emergency shelter?", "High, level ground clear of dead limbs and gullies that can flood."),
            ("How long do you boil clear water at normal elevation?", "A full rolling boil for 1 minute, or 3 minutes above 6,500 feet."),
            ("Does boiling remove fuel or chemicals?", "No. If water smells like fuel or chemicals, find another source and follow local health advice."),
            ("What are the campfire shutdown steps?", "Drown with water, stir, add more water and feel with the back of your hand until cold."),
            ("What are FEMA's three clothing layers?", "A wicking base layer, an insulating middle layer and a wind-and-rain outer shell."),
            ("What do you do with a knife that has a cracked handle or loose lock?", "Do not use it. Repair it safely or retire it."),
        ]),
        "task": "Set up a low tarp shelter test, boil and label one bottle of water, and write the campfire shutdown card.",
        "payoff": "You can now protect yourself from weather, treat water, manage a safe fire and use a knife without rushing.",
    },
    2: {
        "level": 2,
        "title": "Level 2 self-test: navigation, weather, food limits, hygiene, first aid and breakdowns",
        "topics": [
            "survival-exposure-protection",
            "survival-navigation-route",
            "survival-weather-awareness",
            "survival-food-foraging-limits",
            "survival-hygiene-sanitation",
            "survival-first-aid-response",
            "survival-vehicle-breakdown",
        ],
        "questions": _qa([
            ("What are the warning signs of hypothermia and the first response?", "Shivering with confusion, stumbling or drowsiness. Stop, shelter from weather, change into dry layers, warm the person and call emergency services. No alcohol."),
            ("What belongs on a route card?", "Route, start point, vehicle location, who is with you and planned return time."),
            ("When thunder roars, where do you go and how long do you wait?", "A substantial building or a hard-topped vehicle; wait at least 30 minutes after the last thunder."),
            ("What is the safe rule for wild mushrooms and plants?", "Do not eat them without certain identification by a local expert. Apps and cooking are not enough."),
            ("How deep is a cathole and how far from water, camp and trails?", "6 to 8 inches deep and at least 200 feet away."),
            ("What are the first three actions for serious bleeding?", "Check scene safety, call emergency services and follow the dispatcher, then press firmly on the wound with a barrier."),
            ("How do you run a car engine safely for warmth in snow?", "About 10 minutes per hour with a window cracked and the exhaust pipe cleared of snow."),
        ]),
        "task": "Complete one route card, one weather go/no-go card, one hygiene kit check and one first aid response card, then review them with a friend.",
        "payoff": "You can now plan a safer route, read weather risk, refuse risky wild food, keep camp hygienic and give basic first aid or breakdown help until professionals arrive.",
    },
    3: {
        "level": 3,
        "title": "Level 3 self-test: kits, vehicle and RV safety, and the capstone drill",
        "topics": [
            "survival-group-drill",
            "survival-kits-and-checklists",
            "survival-vehicle-rv-safety",
            "survival-study-capstone",
        ],
        "questions": _qa([
            ("How much water does Ready.gov advise storing per person per day?", "At least one gallon per person per day for several days, for drinking and sanitation."),
            ("What do you do when a CO alarm sounds in an RV?", "Get everyone outside to fresh air, call emergency services and do not re-enter until responders say it is safe."),
            ("What do you do first if you smell propane in an RV?", "Avoid flames, sparks, switches and phones; get everyone out; call the propane supplier or your local emergency number (911 in the U.S.) from a safe distance."),
            ("What makes a group drill safe?", "Daylight, a known area, supervision, a phone with signal and an agreed stop signal."),
            ("What should a teach-back include?", "The main idea in plain words, one safe action and when to stop and call for qualified help."),
        ]),
        "task": "Run a 20-minute supervised daylight readiness drill, debrief one gap, fix it and teach one survival rule to a friend.",
        "payoff": "You can now keep home, vehicle and go-bag kits ready, prevent CO and propane disasters in an RV, run a safe drill and teach survival rules to others.",
    },
}


def attach_study_guides(
    topics: Sequence[Dict[str, Any]],
    field_tasks: Dict[str, Dict[str, Any]],
    lessons: Dict[str, Dict[str, Any]],
) -> int:
    """Attach one complete study guide to every Survival topic in ``topics``."""
    attached = 0
    for topic in topics:
        if str(topic.get("domain") or "") != "survival":
            continue
        topic_id = str(topic.get("id") or "")
        base = STUDY_GUIDES.get(topic_id)
        if not base:
            continue
        guide = copy.deepcopy(base)
        curriculum = topic.get("curriculum") if isinstance(topic.get("curriculum"), dict) else {}
        lesson = lessons.get(topic_id) if isinstance(lessons, dict) else None
        task = field_tasks.get(topic_id) if isinstance(field_tasks, dict) else None
        objectives = [str(item) for item in ((lesson or {}).get("objectives") or curriculum.get("objectives") or []) if str(item).strip()]
        guide["topic_id"] = topic_id
        guide["title"] = str(topic.get("title") or topic_id)
        guide["objectives"] = objectives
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
        guide["safety"] = [str(item) for item in (topic.get("safety") or [])]
        guide["safety_explanation"] = copy.deepcopy(topic.get("safety_explanation") or {})
        guide["source_ids"] = [str(card_id) for card_id in ((topic.get("provenance") or {}).get("source_ids") or [])]
        guide["provenance"] = copy.deepcopy(topic.get("provenance") or {})
        topic["study_guide"] = guide
        attached += 1
    return attached


def study_guide_for(topic_id: str) -> Optional[Dict[str, Any]]:
    """Return a safe copy of one Survival study guide, or None."""
    guide = STUDY_GUIDES.get(str(topic_id or ""))
    return copy.deepcopy(guide) if guide else None


def self_tests() -> List[Dict[str, Any]]:
    """Return the four level self-tests in level order."""
    return [copy.deepcopy(LEVEL_SELF_TESTS[level]) for level in sorted(LEVEL_SELF_TESTS)]

