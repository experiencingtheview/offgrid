"""Curriculum content batch A: radio, first aid, navigation, textiles, weather.

Authored plain-language lessons for the offline learning bank. Every topic
maps to verified source cards by id (recorded in EXTRA_CURRICULUM) and uses
short, single-concept steps with hands-on practice.
"""

from __future__ import annotations

from typing import Any, Dict, List


def _mc(prompt: str, options: List[str], answer: str, explanation: str, hint: str, xp: int = 12) -> Dict[str, Any]:
    return {"type": "multiple_choice", "prompt": prompt, "options": list(options), "answer": answer, "explanation": explanation, "hint": hint, "xp": xp}


def _sc(prompt: str, correct: str, wrong1: str, wrong2: str, explanation: str, hint: str, xp: int = 12) -> Dict[str, Any]:
    return {"type": "scenario_choice", "prompt": prompt, "options": [correct, wrong1, wrong2], "answer": correct, "explanation": explanation, "hint": hint, "xp": xp}


def _tf(prompt: str, truth: bool, explanation: str, hint: str, xp: int = 10) -> Dict[str, Any]:
    return {"type": "true_false", "prompt": prompt, "options": ["true", "false"], "answer": "true" if truth else "false", "explanation": explanation, "hint": hint, "xp": xp}


def _fb(prompt: str, accepts: List[str], explanation: str, hint: str, xp: int = 10) -> Dict[str, Any]:
    items = [str(item).lower() for item in accepts]
    return {"type": "fill_blank", "prompt": prompt, "answer": items[0], "accept": items, "explanation": explanation, "hint": hint, "xp": xp}


def _ord(prompt: str, correct: List[str], explanation: str, hint: str, xp: int = 14) -> Dict[str, Any]:
    items = list(correct)
    options = list(reversed(items))
    if options == items:
        options = items[1:] + items[:1]
    return {"type": "order", "prompt": prompt, "options": options, "answer": items, "explanation": explanation, "hint": hint, "xp": xp}


def _final(prompt: str, correct: str, wrong1: str, wrong2: str, explanation: str) -> Dict[str, Any]:
    return {"type": "scenario_choice", "prompt": prompt, "options": [correct, wrong1, wrong2], "answer": correct, "explanation": explanation, "hint": "Choose the plan that lowers risk and checks the result."}


EXTRA_TOPICS: List[Dict[str, Any]] = [
    {
        "id": "radio-weather-alerts",
        "domain": "radio",
        "title": "Weather radio and alert listening",
        "summary": "Use a NOAA Weather Radio or local broadcast to hear official forecasts and alerts, then act on them.",
        "why": "Official weather alerts by radio work when phones and power fail, and they tell you when to move to safety.",
        "risk": "low",
        "essential": 4,
        "keywords": ["weather radio", "alert", "listen", "battery", "forecast"],
        "safety": [
            "Follow official National Weather Service alerts and local emergency instructions before any outdoor plan.",
            "Treat severe weather warnings as emergencies and move to a safe place rather than finishing a task.",
        ],
        "prerequisites": ["radio-basics"],
        "estimated_minutes": 10,
        "custom": False,
    },
    {
        "id": "radio-licensing-channels",
        "domain": "radio",
        "title": "Radio licenses and channel plans",
        "summary": "Learn which radio services need a license, how channel plans work, and why emergency channels stay clear.",
        "why": "Knowing the rules before you press transmit keeps you legal and keeps emergency traffic open for people who need it.",
        "risk": "low",
        "essential": 4,
        "keywords": ["license", "channel", "frequency", "emergency", "rules"],
        "safety": [
            "Check local radio licensing rules and allowed frequencies before transmitting.",
            "Never use emergency channels for routine chat; leave them clear for real emergencies.",
        ],
        "prerequisites": ["radio-weather-alerts"],
        "estimated_minutes": 12,
        "custom": False,
    },
    {
        "id": "radio-net-practice",
        "domain": "radio",
        "title": "Net check-in practice",
        "summary": "Practice a clear, short radio check-in with a call sign and a simple message, guided by net control.",
        "why": "A calm, brief check-in helps a neighborhood net share information quickly without blocking important traffic.",
        "risk": "low",
        "essential": 3,
        "keywords": ["net", "check-in", "call sign", "net control", "message"],
        "safety": [
            "Follow local licensing rules and the net controller's instructions.",
            "Keep emergency channels and emergency traffic clear at all times.",
        ],
        "prerequisites": ["radio-licensing-channels"],
        "estimated_minutes": 12,
        "custom": False,
    },
    {
        "id": "first-aid-bleeding-wounds",
        "domain": "first_aid",
        "title": "Bleeding and wound care",
        "summary": "Recognize serious bleeding, call for help early, apply direct pressure with a barrier and keep the person calm and warm.",
        "why": "Firm pressure and an early call for professional help are the safe first actions for a bleeding wound.",
        "risk": "high",
        "essential": 5,
        "keywords": ["bleeding", "pressure", "barrier", "dressing", "call"],
        "safety": [
            "Call local emergency services for serious bleeding, deep wounds or any emergency; follow dispatcher instructions.",
            "Use gloves or a clean barrier when helping with blood, and stop and get qualified help when unsure.",
        ],
        "prerequisites": ["first-aid-basics"],
        "estimated_minutes": 12,
        "custom": False,
    },
    {
        "id": "first-aid-breathing-emergency",
        "domain": "first_aid",
        "title": "Breathing emergencies: call, support, follow",
        "summary": "Recognize when someone is unresponsive or not breathing normally, call emergency services at once and follow their instructions.",
        "why": "Breathing trouble is always urgent, and a fast, calm call brings trained guidance and help.",
        "risk": "high",
        "essential": 5,
        "keywords": ["breathing", "unresponsive", "emergency", "dispatcher", "calm"],
        "safety": [
            "Call local emergency services immediately if someone is unresponsive or not breathing normally; follow dispatcher instructions.",
            "This is not medical training or diagnosis; take a certified first aid class and stop and get qualified help when unsure.",
        ],
        "prerequisites": ["first-aid-bleeding-wounds"],
        "estimated_minutes": 12,
        "custom": False,
    },
    {
        "id": "first-aid-kit-training-plan",
        "domain": "first_aid",
        "title": "First aid kit and training plan",
        "summary": "Build a simple first aid kit, save emergency numbers and plan a certified first aid class for your household.",
        "why": "A ready kit and real training turn good intentions into safe action when minutes matter.",
        "risk": "high",
        "essential": 4,
        "keywords": ["kit", "training", "contacts", "dressing", "plan"],
        "safety": [
            "This is general preparation only, not medical advice; call local emergency services for a real emergency and follow dispatcher instructions.",
            "Check kit supplies for damage and expiry, and stop and get qualified help for any task beyond your training.",
        ],
        "prerequisites": ["first-aid-breathing-emergency"],
        "estimated_minutes": 12,
        "custom": False,
    },
    {
        "id": "navigation-pace-distance",
        "domain": "navigation",
        "title": "Pace count and map distance",
        "summary": "Count your paces over a known distance, use the map scale and check progress against landmarks as you walk.",
        "why": "Matching map distance to real ground stops small direction errors from becoming long detours.",
        "risk": "medium",
        "essential": 4,
        "keywords": ["pace", "distance", "scale", "landmark", "count"],
        "safety": [
            "Tell someone your route and return time before walking, and carry water and weather protection.",
            "Practice on simple local paths with a partner; stop and check your position if landmarks do not match.",
        ],
        "prerequisites": ["navigation-map-compass"],
        "estimated_minutes": 12,
        "custom": False,
    },
    {
        "id": "navigation-terrain-offline-maps",
        "domain": "navigation",
        "title": "Terrain and offline map backup",
        "summary": "Read contour lines to picture hills and valleys, and keep a paper map as a backup when a phone map loses power or signal.",
        "why": "Terrain explains route effort and flood risk, and a paper map still works with no battery or signal.",
        "risk": "medium",
        "essential": 4,
        "keywords": ["contour", "terrain", "offline", "paper map", "backup"],
        "safety": [
            "Treat steep ground, cliffs and flood channels as hazards; turn back when visibility drops.",
            "Tell someone your plan and keep a paper map and compass as a backup to any device.",
        ],
        "prerequisites": ["navigation-pace-distance"],
        "estimated_minutes": 14,
        "custom": False,
    },
    {
        "id": "navigation-route-drill",
        "domain": "navigation",
        "title": "Plan and walk a safe route drill",
        "summary": "Plan a short local walk with checkpoints, a turn-back time, a weather check and a shared route plan, then walk it.",
        "why": "A written route plan with a turn-back time is the core habit that keeps short walks from turning into emergencies.",
        "risk": "medium",
        "essential": 4,
        "keywords": ["route", "checkpoint", "turn-back", "plan", "check-in"],
        "safety": [
            "Share your route and return time, check the forecast and carry the Ten Essentials for outdoor trips.",
            "Use safe, well-marked local paths; stop and turn back if weather, injury or fading light becomes a risk.",
        ],
        "prerequisites": ["navigation-terrain-offline-maps"],
        "estimated_minutes": 15,
        "custom": False,
    },
    {
        "id": "textiles-basic-stitches",
        "domain": "textiles",
        "title": "Basic hand stitches and buttons",
        "summary": "Learn a running stitch, a backstitch and how to reattach a button so small repairs hold.",
        "why": "Three simple stitches keep clothes, bags and gear working for years without a sewing machine.",
        "risk": "low",
        "essential": 3,
        "keywords": ["running stitch", "backstitch", "button", "needle", "thread"],
        "safety": [
            "Keep needles, pins and scissors away from your fingers and store them in a closed container.",
            "Use good light and stop if a repair needs a machine, leather work or structural safety stitching.",
        ],
        "prerequisites": ["textiles-mending"],
        "estimated_minutes": 12,
        "custom": False,
    },
    {
        "id": "textiles-gear-repair",
        "domain": "textiles",
        "title": "Repairing packs, tarps and straps",
        "summary": "Patch small rips in tarps and packs and reinforce straps with strong thread and small even stitches.",
        "why": "A quick careful patch on a tarp or strap protects gear and avoids an expensive replacement.",
        "risk": "low",
        "essential": 4,
        "keywords": ["patch", "strap", "tarp", "reinforce", "backstitch"],
        "safety": [
            "Do not trust a repaired strap for climbing, lifting people or safety-critical loads; replace it instead.",
            "Keep needles and scissors away from fingers and test any repair with a light load first.",
        ],
        "prerequisites": ["textiles-basic-stitches"],
        "estimated_minutes": 14,
        "custom": False,
    },
    {
        "id": "textiles-care-and-reproofing",
        "domain": "textiles",
        "title": "Care, storage and reproofing gear",
        "summary": "Clean, dry and store fabric gear correctly, and reproof water-resistant items only with the maker's method.",
        "why": "Careful washing, drying and storage make clothes and gear last, and correct reproofing restores rain protection.",
        "risk": "low",
        "essential": 4,
        "keywords": ["wash", "dry", "store", "reproof", "manual"],
        "safety": [
            "Follow the manufacturer's care label and reproofing instructions; never mix cleaning chemicals.",
            "Work in a ventilated space when using proofing products and keep them away from children and flames.",
        ],
        "prerequisites": ["textiles-gear-repair"],
        "estimated_minutes": 12,
        "custom": False,
    },
    {
        "id": "weather-clouds-fronts",
        "domain": "weather",
        "title": "Clouds, fronts and pressure",
        "summary": "Recognize common cloud shapes, understand what a front is and read a falling or rising pressure trend as a clue.",
        "why": "Clouds, wind and pressure give you early signs that the official forecast is about to change.",
        "risk": "medium",
        "essential": 4,
        "keywords": ["cloud", "front", "pressure", "trend", "wind"],
        "safety": [
            "Treat lightning, flash floods and extreme heat or cold as emergencies; move to safety and follow official warnings.",
            "Use sky signs only as a supplement to the official forecast, never as a replacement for warnings.",
        ],
        "prerequisites": ["weather-reading"],
        "estimated_minutes": 12,
        "custom": False,
    },
    {
        "id": "weather-severe-safety",
        "domain": "weather",
        "title": "Severe weather safety moves",
        "summary": "Know the safe moves for lightning, flash floods, severe wind and extreme heat or cold, and act when a warning arrives.",
        "why": "Severe weather is dangerous but predictable enough to plan for, and the right move is often to go indoors early.",
        "risk": "medium",
        "essential": 5,
        "keywords": ["lightning", "flood", "warning", "shelter", "safety"],
        "safety": [
            "When thunder roars go indoors: a substantial building or a hard-topped metal vehicle, and wait at least 30 minutes after the last thunder.",
            "Never walk or drive into flood water; follow official evacuation orders and call emergency services for danger to life.",
        ],
        "prerequisites": ["weather-clouds-fronts"],
        "estimated_minutes": 14,
        "custom": False,
    },
    {
        "id": "weather-observation-log",
        "domain": "weather",
        "title": "Keep a weather observation log",
        "summary": "Record daily cloud, wind, temperature and pressure notes and compare them with the official forecast.",
        "why": "A simple log trains you to compare the forecast with what really happens and to spot fast changes.",
        "risk": "medium",
        "essential": 3,
        "keywords": ["log", "observation", "forecast", "pressure", "compare"],
        "safety": [
            "Observe from a safe place; do not go outside in lightning, flood water or severe wind to take a reading.",
            "Follow official warnings and local emergency services over your own observations.",
        ],
        "prerequisites": ["weather-severe-safety"],
        "estimated_minutes": 12,
        "custom": False,
    },
]

EXTRA_LESSONS: Dict[str, Dict[str, Any]] = {
    "radio-weather-alerts": {
        "story": "A storm is forecast for tonight and the phone signal is weak. A small battery radio sits on the shelf with spare batteries.",
        "hook": "Where can you hear official weather alerts when the internet is down?",
        "objectives": [
            "Describe what NOAA Weather Radio broadcasts for the public.",
            "Prepare a radio with spare power before a storm.",
            "Act on official weather alerts and keep listening for updates.",
        ],
        "steps": [
            _mc("In the weather radio lesson, what is NOAA Weather Radio for?", ["Official weather forecasts and alerts broadcast by the National Weather Service", "Music and chat with no warnings", "Only traffic reports from one city"], "Official weather forecasts and alerts broadcast by the National Weather Service", "NOAA Weather Radio broadcasts continuous National Weather Service information and alerts, including tone alerts on many receivers.", "Choose the option about official weather broadcasts."),
            _tf("A battery or hand-crank weather radio can still receive official alerts when power and phone networks are out.", True, "A radio with its own power source works during outages that silence phones and the internet.", "Think about what still works with no electricity."),
            _ord("Put these weather radio steps in order.", ["Check the forecast and local alerts", "Keep spare batteries with the radio", "Listen for updates and move to safety if a warning comes"], "Preparing power for the radio comes before listening, and acting on warnings comes when they arrive.", "Get the radio ready before you need alerts."),
            _sc("A weather radio gives a severe thunderstorm warning for your area. What do you do?", "Stop outdoor work, move to a safe building and keep listening for updates", "Finish the yard task quickly before the rain starts", "Turn the radio off so it does not distract you", "Official warnings need action: move to a safe place and keep listening for changes.", "Choose the option that moves people to safety."),
        ],
        "order": ["Check the forecast and local alerts", "Keep spare batteries with the radio", "Listen for updates and move to safety if a warning comes"],
        "final": _final("Where should a weather radio live in a household emergency kit?", "With the emergency kit along with spare batteries, checked regularly", "Locked in a car trunk with no batteries", "In a drawer with only a phone charger", "A radio stored with the kit and spare batteries is ready when power and phones fail."),
        "principles": ["NOAA Weather Radio carries official forecasts and alerts.", "Keep spare batteries or a hand crank with the radio.", "Act on official warnings and keep listening."],
    },
    "radio-licensing-channels": {
        "story": "A neighbor hands you a handheld radio and says just pick any channel. Before you press the button, you check the rules.",
        "hook": "Why does the law care which radio channel you use?",
        "objectives": [
            "Explain why many radio services need a license.",
            "Describe what a channel plan is for.",
            "Keep emergency channels clear and follow local rules.",
        ],
        "steps": [
            _mc("In the radio licensing lesson, why do many radio services require a license?", ["To share limited frequencies fairly, reduce interference and follow local law", "To make radios more expensive to own", "To stop people from listening to weather reports"], "To share limited frequencies fairly, reduce interference and follow local law", "Licenses and channel plans organize shared radio frequencies so users do not block each other or emergency traffic.", "Think about sharing a limited resource fairly."),
            _tf("You may use an emergency channel for routine chat when it sounds quiet.", False, "Emergency channels stay clear at all times so real calls for help get through; use agreed non-emergency channels for chat.", "Think about what silence on an emergency channel protects."),
            _ord("Put these channel-plan steps in order.", ["Check local licensing rules for your radio", "Write the agreed local channels and their uses", "Listen first and keep emergency channels clear"], "Rules come first, then a written plan, then careful operating habits.", "Check the rules before writing the channel list."),
            _sc("You want to test a handheld radio on a local channel. What is the safest first move?", "Find the license-free channel plan for your area and listen before transmitting", "Transmit on every channel until someone answers", "Use the emergency channel because it is usually empty", "Checking the local plan and listening first keeps you legal and keeps emergency traffic clear.", "Pick the option that checks rules and listens first."),
        ],
        "order": ["Check local licensing rules for your radio", "Write the agreed local channels and their uses", "Listen first and keep emergency channels clear"],
        "final": _final("What makes a radio channel plan useful in a shared emergency?", "Each channel has a clear agreed purpose and emergency traffic stays clear", "Everyone picks a random channel each hour", "Routine chat fills the emergency channel", "A shared channel plan lets people share news without blocking calls for help."),
        "principles": ["Check local licensing rules before you transmit.", "Write a simple channel plan and share it.", "Keep emergency channels clear for real emergencies."],
    },
    "radio-net-practice": {
        "story": "A neighborhood radio net meets each evening on a local channel. Tonight you have one short message to pass.",
        "hook": "How do you take your turn on a radio net cleanly?",
        "objectives": [
            "Give a short, clear check-in with your call sign.",
            "Listen for net control before transmitting.",
            "Confirm a message was received.",
        ],
        "steps": [
            _mc("In the radio net practice lesson, what should a check-in include?", ["Your call sign, a short clear message and a listen for acknowledgment", "A long story with no call sign", "Music to test the speaker"], "Your call sign, a short clear message and a listen for acknowledgment", "A check-in identifies the operator, passes one short message and confirms it was heard.", "Choose the answer that is brief and identifiable."),
            _tf("On a radio net, listening for the net controller before you speak helps keep the channel orderly.", True, "Net control keeps the channel organized; waiting your turn lets important messages pass first.", "Think about taking turns on a shared channel."),
            _ord("Put these net check-in steps in order.", ["Listen to the net and wait for your turn", "Give your call sign and a short message", "Confirm the message was received and clear the channel"], "Listening and waiting come before transmitting, and confirming comes last.", "Listen first, then speak, then confirm."),
            _sc("Net control asks for check-ins. Your message is urgent but not life-threatening. What do you do?", "Wait for your turn, give your call sign, state the message briefly and confirm it was received", "Talk over the next station to be heard first", "Repeat the message many times without your call sign", "A short identified message in your turn is easier to record and keeps the net moving.", "Choose the option that follows net order."),
        ],
        "order": ["Listen to the net and wait for your turn", "Give your call sign and a short message", "Confirm the message was received and clear the channel"],
        "final": _final("Which check-in is best for a busy emergency net?", "Call sign, one short factual message, then listen and confirm", "A long description of your whole day", "A test tone and music while others wait", "Busy nets need short identified messages so every station gets a turn."),
        "principles": ["Listen first and wait for your turn.", "Use your call sign and keep messages short.", "Confirm receipt and keep emergency traffic clear."],
    },
    "first-aid-bleeding-wounds": {
        "story": "A friend cuts their arm on a broken jar in the kitchen and blood is soaking through a cloth. You are calm and you have a phone.",
        "hook": "What are the first safe steps for a bleeding wound?",
        "objectives": [
            "Call local emergency services for serious bleeding.",
            "Apply firm direct pressure with a clean barrier.",
            "Keep a person calm and warm while waiting for help.",
        ],
        "steps": [
            _sc("A deep cut is bleeding heavily. What comes first?", "Make sure the scene is safe, call local emergency services and press firmly on the wound with a clean barrier", "Rinse the wound and wait to see if it stops", "Try to stitch the wound yourself", "Scene safety and professional help come first, while firm direct pressure slows serious bleeding.", "Choose the action that protects you and calls for expert help."),
            _tf("Using gloves or a clean barrier while pressing on a bleeding wound helps protect you and the person you are helping.", True, "A barrier lowers the risk of contact with blood while you give care.", "Think about protecting both people."),
            _ord("Put these bleeding care steps in order.", ["Check the scene is safe and call local emergency services", "Press firmly on the wound with a clean barrier", "Keep the person calm and warm and follow dispatcher instructions"], "Safe scene, professional call, then direct pressure and comfort while help comes.", "Protect yourself before helping."),
            _fb("To slow serious bleeding, press firmly on the wound with a clean cloth or dressing. This is called direct ____.", ["pressure"], "Firm direct pressure on the wound is the safe basic action for serious bleeding until professional help arrives.", "It is a steady push with your hand."),
        ],
        "order": ["Check the scene is safe and call local emergency services", "Press firmly on the wound with a clean barrier", "Keep the person calm and warm and follow dispatcher instructions"],
        "final": _final("A small kitchen cut stops bleeding after a few minutes of firm pressure. What is a safe next step?", "Clean and cover it if you can, watch for problems and seek medical advice if anything changes", "Ignore it and skip cleaning it", "Stop watching it and leave the dressing off", "Even small wounds need cleaning and watching, and medical advice is wise if anything changes."),
        "principles": ["Check danger and call for help first.", "Use firm direct pressure with a clean barrier.", "Keep the person calm and warm until professionals arrive."],
    },
    "first-aid-breathing-emergency": {
        "story": "At the work shed, someone slumps to the ground and does not respond when you speak. A colleague reaches for their phone.",
        "hook": "What do you do when someone does not respond?",
        "objectives": [
            "Recognize unresponsive or abnormal breathing as an emergency.",
            "Call emergency services immediately and follow dispatcher instructions.",
            "Stay with the person and stay inside your training.",
        ],
        "steps": [
            _sc("Someone is unresponsive and not breathing normally. What do you do?", "Call local emergency services immediately, put the phone on speaker and follow the dispatcher's instructions", "Wait ten minutes to see if they wake up", "Give them food and water first", "Unresponsiveness with abnormal breathing is an emergency; dispatchers can guide you while help is on the way.", "Choose the action that calls for trained help at once."),
            _tf("Breathing trouble and unresponsiveness are emergencies that need a call for professional help right away.", True, "These signs can mean a life-threatening problem, so call emergency services without delay.", "Think about how urgent breathing problems are."),
            _ord("Put these emergency steps in order.", ["Check the scene is safe and see if the person responds", "Call local emergency services and follow dispatcher instructions", "Stay with the person and tell the dispatcher what you see"], "Make the scene safe, call for help, then support the person as the dispatcher guides you.", "Calling for help comes before anything else you try."),
            _fb("If someone does not respond and is not breathing normally, call local ____ services at once.", ["emergency"], "Emergency services can send trained help and guide you by phone.", "It is the number you call for an ambulance."),
        ],
        "order": ["Check the scene is safe and see if the person responds", "Call local emergency services and follow dispatcher instructions", "Stay with the person and tell the dispatcher what you see"],
        "final": _final("You are alone with a person who does not respond. What is the safest action?", "Call local emergency services, put the phone on speaker and follow every instruction from the dispatcher", "Try to diagnose the cause yourself before calling", "Leave them alone to look for a doctor nearby", "A fast call and dispatcher guidance bring the right help and keep you inside safe limits."),
        "principles": ["Unresponsiveness and abnormal breathing are emergencies.", "Call emergency services first and follow dispatcher instructions.", "Do only what you are trained to do and get qualified help."],
    },
    "first-aid-kit-training-plan": {
        "story": "A power cut and a closed road make the household review its emergency supplies. The first aid box is half empty and nobody has taken a class.",
        "hook": "What turns a first aid box into real readiness?",
        "objectives": [
            "List basic items for a household first aid kit.",
            "Keep a checked kit with local emergency numbers.",
            "Plan certified first aid training for the household.",
        ],
        "steps": [
            _mc("In the first aid kit lesson, which item belongs in a basic household first aid kit?", ["Adhesive bandages, clean dressings, gloves and a barrier", "A bottle of unlabeled pills", "A used needle in an open box"], "Adhesive bandages, clean dressings, gloves and a barrier", "A basic kit holds clean dressings and barriers for the first minutes until help arrives.", "Pick the safe, clearly identified supplies."),
            _tf("Taking a certified first aid class is more useful than only owning a first aid kit.", True, "A kit helps, but training to recognize emergencies, call for help and act calmly matters more.", "Think about skill versus supplies."),
            _ord("Put these first aid readiness steps in order.", ["Check the kit for missing, damaged or expired items", "Write local emergency numbers on a card in the kit", "Book a certified first aid and CPR class for the household"], "Check supplies, add emergency numbers, then build real skill with training.", "Check what you have before adding contacts and training."),
            _fb("Write local emergency ____ inside the first aid kit so anyone can call for help quickly.", ["numbers", "number"], "Emergency numbers in the kit let a helper call for professional help without searching.", "They are the phone contacts for police, fire or ambulance."),
        ],
        "order": ["Check the kit for missing, damaged or expired items", "Write local emergency numbers on a card in the kit", "Book a certified first aid and CPR class for the household"],
        "final": _final("Your household wants to be ready for injuries. What is the strongest plan?", "Keep a checked kit, post local emergency numbers and take certified first aid training", "Buy a large kit and never open it", "Rely on searching the internet during an injury", "A checked kit, clear emergency numbers and real training make a household ready."),
        "principles": ["A kit is only useful when checked and complete.", "Certified training matters more than gear alone.", "Call local emergency services and follow dispatcher instructions."],
    },
    "navigation-pace-distance": {
        "story": "You are walking a trail with a paper map. The map says the next junction is a short distance, but your legs cannot read map scale.",
        "hook": "How can you measure walking distance with no bike computer or phone?",
        "objectives": [
            "Count your own paces over a known distance.",
            "Use the map scale with your pace count.",
            "Check landmarks and stop when the ground does not match the map.",
        ],
        "steps": [
            _mc("In the pace count lesson, what is a pace count used for?", ["Estimating how far you have walked by counting your steps over a known distance", "Measuring wind speed", "Finding magnetic north"], "Estimating how far you have walked by counting your steps over a known distance", "Counting paces over a known distance gives you a personal ruler for the trail.", "Think about measuring distance with your steps."),
            _tf("To use a pace count, you first count your paces over a measured distance and write down your own number.", True, "People have different stride lengths, so you calibrate your pace count on a known distance first.", "Think about why your own number matters."),
            _ord("Put these pace-count steps in order.", ["Measure a known distance and count your paces", "Note your pace count for that distance", "Use it with the map scale and check landmarks as you walk"], "Calibrate first, write the number, then use it with the map scale on the trail.", "Measure and count before walking the route."),
            _fb("A map ____ explains how a measured length on the map relates to real distance on the ground.", ["scale"], "The map scale converts map distance into real ground distance.", "It is the ratio printed on the map."),
        ],
        "order": ["Measure a known distance and count your paces", "Note your pace count for that distance", "Use it with the map scale and check landmarks as you walk"],
        "final": _final("Your landmarks do not match the map after a long stretch. What is the best step?", "Stop, check your bearing, pace count and map position before moving on", "Walk faster until you see a familiar place", "Ignore the map and follow any path downhill", "Stopping to recheck bearing, distance and landmarks catches an error before it grows."),
        "principles": ["Calibrate your own pace count first.", "Use the map scale and check landmarks along the way.", "Stop and recheck when the ground does not match the map."],
    },
    "navigation-terrain-offline-maps": {
        "story": "The phone map loses signal in a valley. In your pocket is a folded paper map with lines that show the hills around you.",
        "hook": "How do you read terrain from a flat paper map?",
        "objectives": [
            "Read contour lines for steepness.",
            "Use a paper map as a backup to phone maps.",
            "Plan routes away from steep edges and flood channels.",
        ],
        "steps": [
            _mc("In the terrain lesson, what do contour lines on a topographic map show?", ["The shape and steepness of the land", "The names of roads only", "The time of sunrise"], "The shape and steepness of the land", "Contour lines join points of equal height, so their spacing shows slopes, hills and valleys.", "Pick the answer about the shape of the ground."),
            _tf("A paper map keeps working when a phone battery dies or there is no signal.", True, "A folded paper map needs no battery and no network, so it makes a reliable backup.", "Think about what happens with no power or signal."),
            _ord("Put these terrain-planning steps in order.", ["Check the forecast and pack a paper map and compass", "Read the contour lines for steep slopes and low valleys", "Plan a route that avoids steep edges and flood channels"], "Check conditions and tools first, read the land, then choose a safer route.", "Gather tools before reading the terrain."),
            _fb("Closely spaced ____ lines on a map mean a steep slope.", ["contour"], "When contour lines sit close together, the ground rises quickly, which means a steep slope.", "It is the line showing equal height."),
        ],
        "order": ["Check the forecast and pack a paper map and compass", "Read the contour lines for steep slopes and low valleys", "Plan a route that avoids steep edges and flood channels"],
        "final": _final("Your route crosses a narrow valley and the forecast warns of heavy rain. What is the safest choice?", "Plan a route away from the valley floor and flood channels, and turn back if rain starts", "Take the valley path because it looks shorter", "Rely only on the phone map with no paper backup", "A valley can flood fast, so route planning should stay off the valley floor and keep a paper backup."),
        "principles": ["Contour lines show land shape and steepness.", "Keep a paper map and compass as a backup.", "Avoid steep edges and flood channels when planning."],
    },
    "navigation-route-drill": {
        "story": "You want a short weekend walk on a local trail. Before leaving, you sit at the table with a map, a notebook and the weather forecast.",
        "hook": "What goes on a simple route plan?",
        "objectives": [
            "Write checkpoints and a turn-back time.",
            "Share the route plan and check the forecast.",
            "Walk the route and turn back on time.",
        ],
        "steps": [
            _mc("In the route drill lesson, which item belongs in a plan before a local walk?", ["Start point, checkpoints, turn-back time and who has a copy of the plan", "Only the name of the trail", "A list of shops at the end"], "Start point, checkpoints, turn-back time and who has a copy of the plan", "A written plan with checkpoints and a turn-back time tells a helper where to look and when.", "Choose the answer a helper could use."),
            _tf("Setting a turn-back time before a walk helps you avoid being out after dark or in bad weather.", True, "A fixed turn-back time makes the decision to return before you are tired or the weather changes.", "Think about deciding to turn back before you are tired."),
            _ord("Put these route drill steps in order.", ["Check the forecast and choose a safe marked path", "Write checkpoints and a turn-back time and share the plan", "Walk the route, check landmarks and return by the turn-back time"], "Plan and share first, then walk and keep the planned return time.", "Plan before you walk."),
            _sc("At your turn-back time you are only halfway around the loop. What do you do?", "Turn back by the planned route and tell your contact you are returning", "Continue the full loop and ignore the time", "Leave the path to find a shortcut through steep ground", "The turn-back time is the safe limit; returning on the planned route lowers risk.", "Pick the option that respects the plan."),
        ],
        "order": ["Check the forecast and choose a safe marked path", "Write checkpoints and a turn-back time and share the plan", "Walk the route, check landmarks and return by the turn-back time"],
        "final": _final("What makes a route plan ready to share with a friend?", "A clear route, checkpoints, a turn-back time and a check-in plan", "A rough idea to walk somewhere near a hill", "A promise to call after dark if there is signal", "A clear written plan with checkpoints and a check-in gives a helper useful information."),
        "principles": ["Plan checkpoints and a turn-back time before leaving.", "Share the plan and check the forecast.", "Turn back on time and stay on safe marked paths."],
    },
    "textiles-basic-stitches": {
        "story": "A shirt loses a button and a hem comes loose on a work jacket. A small sewing kit sits on the table.",
        "hook": "Which simple stitch holds best, and when?",
        "objectives": [
            "Describe a running stitch and a backstitch.",
            "Reattach a button with thread and a needle.",
            "Finish and check a small repair.",
        ],
        "steps": [
            _mc("In the basic stitches lesson, which stitch is a strong back-and-forth stitch used to make a seam hold?", ["Backstitch", "A single loose loop", "A knot with no thread"], "Backstitch", "A backstitch goes forward and back through the same area, so it locks together and holds under use.", "Pick the stitch that doubles back on itself."),
            _tf("A running stitch is a quick line of small stitches used for light holds and basting.", True, "A running stitch goes in and out in a simple line. It is fast and good for light tasks or holding fabric before a stronger stitch.", "Think about a simple in-and-out line of stitches."),
            _ord("Put these button-sewing steps in order.", ["Thread the needle and knot the end", "Sew through the button holes and fabric several times", "Wind the thread around the stitches and knot to secure"], "Thread first, sew several passes for strength, then secure the thread so the button stays on.", "Prepare the needle before sewing, and finish last."),
            _fb("To repair a hem, use small even ____ so the fabric does not bunch up.", ["stitches"], "Small even stitches spread the pull along the hem and keep the fabric flat.", "They are the small loops made with a needle."),
        ],
        "order": ["Thread the needle and knot the end", "Sew through the button holes and fabric several times", "Wind the thread around the stitches and knot to secure"],
        "final": _final("What is the best way to reattach a button that keeps coming loose?", "Sew through the button holes several times with doubled thread and finish with a knot", "Use one stitch through one hole", "Glue the button to the fabric", "Several passes with doubled thread and a secure knot give the button real holding strength."),
        "principles": ["Match thread and needle to the fabric.", "Backstitch for strong seams; running stitch for light holds.", "Finish with a knot and check the hold gently."],
    },
    "textiles-gear-repair": {
        "story": "The tarp has a tear at a corner and the backpack strap is fraying. You have spare fabric, strong thread and a needle.",
        "hook": "How do you make a patch that does not tear the fabric again?",
        "objectives": [
            "Cut and fit a rounded patch over a tear.",
            "Sew a patch with small even backstitches.",
            "Test a repair gently and know when to replace gear.",
        ],
        "steps": [
            _mc("In the gear repair lesson, what shape should a patch on a tarp or pack roughly be?", ["A rounded patch slightly larger than the tear", "A thin strip across only the tear", "A stiff plate that does not bend"], "A rounded patch slightly larger than the tear", "Rounded corners spread the pull and do not peel up like sharp corners do.", "Think about corners that catch and pull."),
            _tf("A repaired strap should be tested with a light load before you trust it, and never used for climbing or lifting people.", True, "A home repair is fine for light gear, but safety loads need certified gear or a professional repair.", "Think about loads that can hurt someone if they fail."),
            _ord("Put these gear patch steps in order.", ["Clean and dry the area around the tear", "Pin the rounded patch over the tear", "Sew small even backstitches around the patch and test gently"], "Clean and dry fabric first, then pin, then sew and test.", "Prepare the surface before pinning the patch."),
            _sc("A pack strap breaks while carrying a heavy load. What is the safest choice?", "Replace the strap or have it repaired by a professional; do not trust a home stitch for heavy or safety loads", "Sew one quick stitch and keep carrying the heavy load", "Tie the strap with a loose thread", "Heavy or safety loads need a proper repair or replacement so the strap cannot fail.", "Pick the option that does not risk a sudden failure."),
        ],
        "order": ["Clean and dry the area around the tear", "Pin the rounded patch over the tear", "Sew small even backstitches around the patch and test gently"],
        "final": _final("You finish a tarp patch. What is the right final check?", "Let it set, then test with a light water spray or gentle pull and store it dry", "Pull as hard as you can to prove it is strong", "Pack it away wet without checking", "A gentle test and dry storage show the patch holds without stressing the fabric."),
        "principles": ["Clean and dry the fabric before patching.", "Use a rounded patch and small even backstitches.", "Test gently; replace gear used for safety loads."],
    },
    "textiles-care-and-reproofing": {
        "story": "A rain jacket no longer beads water on the shoulders. The care label says how to wash and reproof it.",
        "hook": "How do you clean and restore water-resistant gear without damaging it?",
        "objectives": [
            "Read and follow the care label.",
            "Wash and dry gear without mixing chemicals.",
            "Reproof and store gear correctly.",
        ],
        "steps": [
            _mc("In the care and reproofing lesson, what should you read before washing or reproofing a rain jacket?", ["The manufacturer's care label and instructions", "A random comment on a video", "The price tag only"], "The manufacturer's care label and instructions", "Fabrics and finishes differ, so the maker's label is the safe source for washing and reproofing.", "Pick the source written for this exact item."),
            _tf("Mixing cleaning products can make dangerous fumes, so use only what the label says and work in a ventilated space.", True, "Some cleaners react to make harmful gas. Follow the label, never mix products and keep fresh air moving.", "Think about fumes from mixed cleaners."),
            _ord("Put these gear care steps in order.", ["Brush off loose dirt and check the care label", "Wash and dry as the manufacturer directs", "Apply the maker's reproofing product in a ventilated space and store dry"], "Dirt and label checks come first, then washing and drying, then reproofing and storage.", "Clean the item before you proof it."),
            _fb("A water-____ finish helps rain bead up and roll off a jacket.", ["repellent"], "A water-repellent finish makes water form beads so it rolls off instead of soaking in.", "It is the word for pushing water away."),
        ],
        "order": ["Brush off loose dirt and check the care label", "Wash and dry as the manufacturer directs", "Apply the maker's reproofing product in a ventilated space and store dry"],
        "final": _final("How should clean, dry gear be stored for the season?", "Clean, fully dry and loosely folded in a dry, cool place away from direct sun", "Damp and sealed in a plastic bag", "Wet on a hot sunny windowsill for weeks", "Dry, cool storage protects fabrics and finishes from mold and sun damage."),
        "principles": ["Follow the care label and maker's reproofing instructions.", "Use cleaning products in a ventilated space and never mix them.", "Store gear clean and fully dry."],
    },
    "weather-clouds-fronts": {
        "story": "The morning sky is clear, but by afternoon thin high clouds thicken and the wind shifts. You check the pressure trend on the weather page.",
        "hook": "What do clouds and pressure tell you about changing weather?",
        "objectives": [
            "Describe a front and a pressure trend.",
            "Use cloud and wind changes as clues.",
            "Keep the official forecast as the main guide.",
        ],
        "steps": [
            _mc("In the clouds and fronts lesson, what is a front?", ["The boundary between two air masses", "A type of cloud that never moves", "A unit of temperature"], "The boundary between two air masses", "A front is where two air masses with different temperature and moisture meet, often bringing cloud and wind changes.", "Think about where two air masses meet."),
            _tf("A falling barometric pressure trend often comes with approaching bad weather.", True, "Barometric pressure is air pressure. A falling trend often goes with approaching unsettled weather, while rising pressure often goes with clearing.", "Think about pressure before a storm."),
            _ord("Put these sky-reading steps in order.", ["Check the official forecast first", "Note cloud shapes and wind direction", "Watch the pressure trend and plan a safety margin"], "The official forecast comes first, then your own sky notes, then a plan with spare time.", "Start with the official forecast."),
            _fb("The boundary between two air masses is called a ____.", ["front"], "A front marks the edge where two air masses meet and weather often changes.", "It is a short word for the boundary."),
        ],
        "order": ["Check the official forecast first", "Note cloud shapes and wind direction", "Watch the pressure trend and plan a safety margin"],
        "final": _final("High clouds thicken, wind shifts and pressure is falling before a long walk. What do you do?", "Check the official forecast and warnings, then plan a shorter route with a shelter option", "Ignore the signs because the morning was sunny", "Wait on a ridge to watch the storm arrive", "Changing sky signs plus falling pressure are a reason to check warnings and keep a shorter plan with shelter."),
        "principles": ["Check the official forecast first.", "Clouds, wind and pressure trends are clues that weather is changing.", "Plan a shorter route and a shelter option when signs turn bad."],
    },
    "weather-severe-safety": {
        "story": "Thunder starts rumbling while you are working in the yard. The sky is still bright overhead.",
        "hook": "What is the safe move when you hear thunder?",
        "objectives": [
            "Name a safe shelter during thunder and lightning.",
            "Know the 30-minute wait after the last thunder.",
            "Move to higher ground and follow official warnings.",
        ],
        "steps": [
            _mc("In the severe weather lesson, what is the safe shelter when thunder is in the area?", ["A substantial building or a hard-topped metal vehicle with windows closed", "Under a tall isolated tree", "A small open-sided garden shed"], "A substantial building or a hard-topped metal vehicle with windows closed", "The National Weather Service says no place outside is safe in a thunderstorm; substantial buildings and hard-topped vehicles give the best protection.", "Pick the option with walls, wiring or metal around you."),
            _tf("The National Weather Service advises waiting at least 30 minutes after the last thunder before going back outside.", True, "Lightning can strike after the rain ends, so wait at least 30 minutes after the last thunder.", "It is a half-hour wait after the last rumble."),
            _ord("Put these severe weather steps in order.", ["Hear thunder or get an official warning", "Move at once to a substantial building or hard-topped vehicle", "Wait at least 30 minutes after the last thunder before going out"], "Act as soon as thunder is heard, get inside, then wait the full 30 minutes.", "Move indoors as soon as you hear thunder."),
            _sc("A road ahead is covered by moving flood water. What do you do?", "Turn around and find a safer route; never walk or drive into flood water", "Drive through fast because the road looks solid underneath", "Walk across to test the depth", "Flood water can hide washed-out ground and move fast; turn around and choose a safer route.", "Pick the option that stays out of the water."),
        ],
        "order": ["Hear thunder or get an official warning", "Move at once to a substantial building or hard-topped vehicle", "Wait at least 30 minutes after the last thunder before going out"],
        "final": _final("Which plan fits a day with a severe thunderstorm warning?", "Stay near a substantial building, keep a weather radio or phone alert on and move inside when thunder is heard", "Plan an exposed ridge walk and watch the storm", "Shelter under the tallest tree if rain starts", "Shelter close by plus official alerts plus the 30-minute rule lower lightning risk."),
        "principles": ["When thunder roars, go indoors.", "Wait at least 30 minutes after the last thunder.", "Never enter flood water; turn around."],
    },
    "weather-observation-log": {
        "story": "You tape a simple table to the wall: date, clouds, wind, temperature and pressure. Each morning you add one line.",
        "hook": "How does a short weather log sharpen your eye?",
        "objectives": [
            "Record a simple daily weather observation.",
            "Compare notes with the official forecast.",
            "Keep safety decisions based on official warnings.",
        ],
        "steps": [
            _mc("In the observation log lesson, why compare your notes with the official forecast?", ["To notice how the forecast changed and what signs came before the change", "To prove the weather service wrong", "To replace official warnings with your own"], "To notice how the forecast changed and what signs came before the change", "Comparing notes with the forecast builds your eye for patterns and for how conditions change.", "Think about learning from the gap between forecast and sky."),
            _tf("A weather log is a learning tool; official warnings still come first for safety decisions.", True, "Your notes help you learn, but safety decisions follow the National Weather Service and local officials.", "Think about whose warning you should trust in an emergency."),
            _ord("Put these log steps in order.", ["Write the official forecast for the day", "Note clouds, wind, temperature and pressure", "Compare your notes with what actually happened"], "Start from the forecast, record your own safe observations, then compare at the end of the day.", "Copy the forecast before watching the sky."),
            _sc("Severe weather is approaching while you keep your log. What do you do?", "Stop observing from unsafe places, move to safety and rely on official warnings", "Go outside to record the strongest wind", "Stay on the hill to watch the lightning and finish the table", "No observation is worth an injury; move to safety and follow official warnings.", "Choose safety over data."),
        ],
        "order": ["Write the official forecast for the day", "Note clouds, wind, temperature and pressure", "Compare your notes with what actually happened"],
        "final": _final("After two weeks of notes, what is a useful next step?", "Review patterns, keep noting official warnings and share what you learned with your household", "Throw the notes away because weather changed once", "Use the log to ignore a fresh official warning", "Reviewing the log turns notes into useful local awareness without replacing official warnings."),
        "principles": ["Log the official forecast before the day starts.", "Record what you see from a safe place.", "Official warnings come first for safety decisions."],
    },
}

EXTRA_CURRICULUM: Dict[str, Dict[str, Any]] = {
    "radio-weather-alerts": {
        "level_goal": "Hear official weather alerts on a radio and act on them.",
        "practice": "Find a NOAA Weather Radio or local broadcast station, check its batteries and note the next forecast.",
        "check": "Name the official source of weather radio alerts and one safe action when a warning comes.",
        "project": "Add a working radio with spare batteries to the household emergency kit.",
        "payoff": "You can tune in to official weather alerts when phones and power fail.",
        "review_prompts": ["What does NOAA Weather Radio broadcast?", "What do you do as soon as a warning arrives?"],
        "source_ids": ["nwr-weather-radio", "nws-safety", "noaa-jetstream"],
    },
    "radio-licensing-channels": {
        "level_goal": "Know which radio services need a license and how a channel plan works.",
        "practice": "Write a small channel plan for a local household radio and mark which channels are kept clear.",
        "check": "Explain why emergency channels stay clear and when a license is needed.",
        "project": "Make a one-page local radio card with allowed channels and emergency contacts.",
        "payoff": "You can choose a legal radio channel and keep emergency traffic clear.",
        "review_prompts": ["Why do some radio services need a license?", "When may you use an emergency channel?"],
        "source_ids": ["fcc-radio", "arrl-emergency", "nwr-weather-radio"],
    },
    "radio-net-practice": {
        "level_goal": "Take a calm, clear turn on a local radio net.",
        "practice": "Write a 15-word check-in with a call sign and one fact, then read it aloud with a timer.",
        "check": "List the three parts of a good check-in.",
        "project": "Join or listen to one local net and write down its schedule and channel.",
        "payoff": "You can pass a short radio message without blocking the channel.",
        "review_prompts": ["What comes first before you transmit on a net?", "What belongs in a check-in?"],
        "source_ids": ["arrl-emergency", "fcc-radio", "nwr-weather-radio"],
    },
    "first-aid-bleeding-wounds": {
        "level_goal": "Respond safely to a bleeding wound with a call for help and direct pressure.",
        "practice": "Write the steps for scene safety, calling emergency services and direct pressure on a card.",
        "check": "Say what direct pressure means and when to call emergency services.",
        "project": "Add gloves, clean dressings and a barrier to the household first aid kit.",
        "payoff": "You can apply firm direct pressure safely while professional help is on the way.",
        "review_prompts": ["What are the first two actions for serious bleeding?", "Why use a clean barrier?"],
        "source_ids": ["medlineplus-first-aid", "nhs-first-aid", "redcross-prepare"],
    },
    "first-aid-breathing-emergency": {
        "level_goal": "Recognize a breathing emergency and call for dispatcher guidance at once.",
        "practice": "Write a short call script with your address and what you see, and save the local emergency number.",
        "check": "What do you do first when someone is unresponsive and not breathing normally?",
        "project": "Post local emergency numbers by the phone and in the first aid kit.",
        "payoff": "You can call for help early and follow dispatcher instructions calmly.",
        "review_prompts": ["What signs mean a breathing emergency?", "Who guides you after you call?"],
        "source_ids": ["medlineplus-first-aid", "nhs-first-aid", "redcross-prepare"],
    },
    "first-aid-kit-training-plan": {
        "level_goal": "Build a checked first aid kit and plan certified training.",
        "practice": "Lay out the first aid kit, check every item and add emergency numbers on a card.",
        "check": "Name three items in a basic kit and one reason training matters more than gear.",
        "project": "Book a certified first aid and CPR class for the household.",
        "payoff": "You can keep a ready first aid kit and take the next step to real training.",
        "review_prompts": ["What belongs in a basic first aid kit?", "Why does the lesson recommend certified training?"],
        "source_ids": ["redcross-prepare", "ready-kit", "nhs-first-aid"],
    },
    "navigation-pace-distance": {
        "level_goal": "Measure walking distance with your own pace count and the map scale.",
        "practice": "Measure 100 meters on a quiet path, count your paces twice and write your average.",
        "check": "How do you calibrate a pace count, and how do you use it with a map?",
        "project": "Mark a 100-meter practice line near home and record your pace count for future walks.",
        "payoff": "You can estimate distance walked and check it against a map.",
        "review_prompts": ["Why calibrate your own pace count?", "What do you do when landmarks do not match the map?"],
        "source_ids": ["usgs-maps", "nps-navigation"],
    },
    "navigation-terrain-offline-maps": {
        "level_goal": "Read terrain from contour lines and keep a paper map ready.",
        "practice": "Find three contour shapes on a local topographic map and note where the slope is steep.",
        "check": "What do close contour lines mean, and why carry a paper map?",
        "project": "Pack a paper local map and compass in the household emergency kit.",
        "payoff": "You can picture hills and valleys from a map and keep navigating without a phone.",
        "review_prompts": ["What do contour lines show?", "What makes a paper map a useful backup?"],
        "source_ids": ["usgs-maps", "nps-navigation", "nws-safety"],
    },
    "navigation-route-drill": {
        "level_goal": "Plan a short safe walk with checkpoints and a turn-back time.",
        "practice": "Write a route card for a local walk: checkpoints, turn-back time, weather check and check-in person.",
        "check": "Name three things a route plan must include.",
        "project": "Walk the planned local route with a partner and return by the turn-back time.",
        "payoff": "You can share a route plan and walk a short route safely.",
        "review_prompts": ["What goes in a route plan?", "What do you do at the turn-back time?"],
        "source_ids": ["nps-navigation", "usgs-maps", "ready-plan"],
    },
    "textiles-basic-stitches": {
        "level_goal": "Use a running stitch and backstitch, and reattach a button.",
        "practice": "Sew a row of running stitches and a row of backstitches on a scrap cloth, then reattach a button.",
        "check": "When do you use a running stitch and when a backstitch?",
        "project": "Fix one loose button and one open hem on clothes you already own.",
        "payoff": "You can make small clothing repairs that hold.",
        "review_prompts": ["Which stitch is stronger for a seam?", "How do you finish a button so it stays on?"],
        "source_ids": ["extension-cooperative", "epa-recycling"],
    },
    "textiles-gear-repair": {
        "level_goal": "Patch a small tarp or pack tear safely.",
        "practice": "Cut a rounded patch from scrap fabric and pin it over a small tear on an old cloth or tarp.",
        "check": "Why use a rounded patch and why test a repair with a light load?",
        "project": "Patch one torn tarp corner and store the kit with the tarp.",
        "payoff": "You can extend the life of simple gear with a careful patch.",
        "review_prompts": ["What shape should a tarp patch be?", "When should a strap be replaced instead of repaired?"],
        "source_ids": ["extension-cooperative", "epa-recycling"],
    },
    "textiles-care-and-reproofing": {
        "level_goal": "Care for and reproof water-resistant gear using the maker's method.",
        "practice": "Find the care label on one rain jacket or tarp and write down its wash and reproof steps.",
        "check": "Why follow the care label, and why work in a ventilated space?",
        "project": "Clean, dry and store one piece of outdoor gear for the season.",
        "payoff": "You can keep rain gear working longer with safe care and storage.",
        "review_prompts": ["What should you check before washing gear?", "How should clean gear be stored?"],
        "source_ids": ["extension-cooperative", "epa-recycling"],
    },
    "weather-clouds-fronts": {
        "level_goal": "Read basic cloud, wind and pressure clues alongside the forecast.",
        "practice": "Sketch the clouds you see for three days and note wind direction and pressure trend.",
        "check": "What is a front and what does falling pressure often mean?",
        "project": "Keep a five-day sky sketch and compare it with the official forecast.",
        "payoff": "You can spot early signs that weather is about to change.",
        "review_prompts": ["What is a front?", "What does a falling pressure trend suggest?"],
        "source_ids": ["noaa-jetstream", "nws-safety"],
    },
    "weather-severe-safety": {
        "level_goal": "Make the safe moves for thunder, lightning and flood water.",
        "practice": "Write a small card with the thunder rule, the 30-minute wait and the flood-water rule.",
        "check": "Where is safe shelter in a thunderstorm, and how long do you wait after the last thunder?",
        "project": "Locate the nearest substantial building and hard-topped vehicle on your regular routes.",
        "payoff": "You can move to safety before severe weather catches you outside.",
        "review_prompts": ["What is safe shelter during thunder?", "What do you do when a road is flooded?"],
        "source_ids": ["nws-safety", "nwr-weather-radio", "cdc-preparedness"],
    },
    "weather-observation-log": {
        "level_goal": "Keep a short weather log and compare it with official forecasts.",
        "practice": "Make a five-row table for date, clouds, wind, temperature and pressure and fill one row today.",
        "check": "Why compare your log with the forecast, and whose warnings come first?",
        "project": "Fill the weather log for five days and write two patterns you notice.",
        "payoff": "You can observe weather carefully from a safe place and learn from official forecasts.",
        "review_prompts": ["What does a weather log record?", "What do you do if severe weather approaches while observing?"],
        "source_ids": ["nws-safety", "noaa-jetstream", "nwr-weather-radio"],
    },
}

EXTRA_FIELD_TASKS: Dict[str, Dict[str, Any]] = {
    "radio-weather-alerts": {
        "title": "Tune in to a weather radio check",
        "steps": [
            "Find a NOAA Weather Radio station or local broadcast that carries official forecasts.",
            "Check that the radio works and has spare batteries or a hand crank.",
            "Write down the next forecast and any warnings you hear.",
        ],
        "tools": ["Battery or hand-crank radio", "Spare batteries", "Notebook"],
    },
    "radio-licensing-channels": {
        "title": "Write a local radio channel plan",
        "steps": [
            "Look up the licensing rules for your radio and area.",
            "List the channels your household may use and what each is for.",
            "Mark emergency channels as keep clear and share the plan.",
        ],
        "tools": ["Radio manual", "Paper", "Pencil"],
    },
    "radio-net-practice": {
        "title": "Practice a one-minute net check-in",
        "steps": [
            "Write a short message of ten to fifteen words with your call sign.",
            "Listen first, then read the message aloud in a calm voice.",
            "Time it and cut any extra words.",
        ],
        "tools": ["Radio or phone timer", "Notebook"],
    },
    "first-aid-bleeding-wounds": {
        "title": "Make a bleeding-care reminder card",
        "steps": [
            "Write the emergency number and the words scene safe, call, direct pressure.",
            "List where gloves and clean dressings are kept.",
            "Add a line to follow dispatcher instructions and check the card with the kit.",
        ],
        "tools": ["Index card", "Pen", "Gloves and clean dressing"],
    },
    "first-aid-breathing-emergency": {
        "title": "Write an emergency call script",
        "steps": [
            "Write your address and the local emergency number on a card.",
            "Write three lines: who needs help, where you are and that the person is not breathing normally.",
            "Practice reading the script calmly from start to finish.",
        ],
        "tools": ["Paper", "Pen", "Phone or card holder"],
    },
    "first-aid-kit-training-plan": {
        "title": "Audit a household first aid kit",
        "steps": [
            "Lay out the kit and remove damaged or expired items.",
            "Add clean dressings, gloves and a barrier, plus a card with local emergency numbers.",
            "Find one local certified first aid class and write down how to book it.",
        ],
        "tools": ["First aid box", "Paper", "Pen"],
    },
    "navigation-pace-distance": {
        "title": "Calibrate your pace count on 100 meters",
        "steps": [
            "Measure 100 meters on a quiet path with a tape or phone step app.",
            "Walk it normally and count your paces twice.",
            "Write your average pace count and use it with a local map scale.",
        ],
        "tools": ["Tape measure or marked path", "Notebook", "Local map"],
    },
    "navigation-terrain-offline-maps": {
        "title": "Read contour lines on a local map",
        "steps": [
            "Open a local topographic map and find a hill and a valley.",
            "Mark one spot with closely spaced contour lines and one with wide spacing.",
            "Write which route would be easier and why.",
        ],
        "tools": ["Paper topographic map", "Pencil", "Notebook"],
    },
    "navigation-route-drill": {
        "title": "Plan and walk a short route drill",
        "steps": [
            "Choose a safe, well-marked local path and check the forecast.",
            "Write checkpoints, a turn-back time and the name of a check-in person.",
            "Share the plan, walk the route and check in when you return.",
        ],
        "tools": ["Local map", "Notebook", "Compass", "Phone or shared plan card"],
    },
    "textiles-basic-stitches": {
        "title": "Sew a button and a backstitch sampler",
        "steps": [
            "Thread a needle with thread matched to a scrap of cloth.",
            "Sew one row of running stitches and one row of backstitches.",
            "Reattach a loose button with doubled thread and a secure knot.",
        ],
        "tools": ["Needle", "Thread", "Scrap cloth", "Button"],
    },
    "textiles-gear-repair": {
        "title": "Patch a tarp tear with a rounded patch",
        "steps": [
            "Clean and dry the area around a small tear in an old tarp or cloth.",
            "Cut a rounded patch slightly larger than the tear and pin it in place.",
            "Sew small backstitches around the patch and test gently with light water or a gentle pull.",
        ],
        "tools": ["Scrap fabric", "Needle", "Strong thread", "Pins", "Scissors"],
    },
    "textiles-care-and-reproofing": {
        "title": "Clean and store one rain jacket",
        "steps": [
            "Read the care label and write down the wash and reproof instructions.",
            "Brush off dirt and wash and dry the item as the label directs.",
            "Store it clean and fully dry in a cool, dry place.",
        ],
        "tools": ["Rain jacket or tarp", "Soft brush", "Notebook"],
    },
    "weather-clouds-fronts": {
        "title": "Sketch clouds and note the pressure trend",
        "steps": [
            "Copy the official forecast for today from a weather source.",
            "Sketch the clouds you see from a safe window and note wind direction.",
            "Write the pressure trend and compare it with the forecast.",
        ],
        "tools": ["Notebook", "Pencil", "Official forecast source"],
    },
    "weather-severe-safety": {
        "title": "Make a thunder-and-flood safety card",
        "steps": [
            "Write the rule: when thunder roars, go indoors, and wait 30 minutes after the last thunder.",
            "Add the flood rule: turn around at flood water and never walk or drive into it.",
            "Mark the nearest substantial building and hard-topped vehicle on your regular routes.",
        ],
        "tools": ["Index card", "Pen", "Local map"],
    },
    "weather-observation-log": {
        "title": "Start a five-day weather log",
        "steps": [
            "Draw a table with date, clouds, wind, temperature and pressure columns.",
            "Write today's official forecast and your safe observation from a window or porch.",
            "Compare at the end of the day and repeat for five days.",
        ],
        "tools": ["Notebook", "Pencil", "Official forecast source"],
    },
}

EXTRA_GLOSSARY: List[Dict[str, str]] = [
    {"term": "NOAA Weather Radio", "definition": "A radio service run by the U.S. National Weather Service that broadcasts official forecasts, warnings and alerts, often with a tone alert."},
    {"term": "weather alert", "definition": "An official message from a weather service about dangerous or changing weather; act on warnings and follow local officials."},
    {"term": "frequency", "definition": "The rate of radio waves that identifies a channel; use only frequencies your local rules allow."},
    {"term": "net control", "definition": "The operator who keeps a radio net in order by inviting stations to check in one at a time."},
    {"term": "responsiveness", "definition": "Whether a person reacts when you speak to them or touch their shoulders; if not, treat it as an emergency and call for help."},
    {"term": "pace count", "definition": "The number of steps you take over a known distance, used to estimate how far you have walked."},
    {"term": "contour line", "definition": "A line on a topographic map that joins points of equal height; close lines mean a steep slope."},
    {"term": "backstitch", "definition": "A strong hand stitch that goes forward and back through the same area so the seam holds under use."},
    {"term": "running stitch", "definition": "A simple hand stitch that goes in and out in a line; quick for light holds and basting."},
    {"term": "reproofing", "definition": "Restoring a water-repellent finish to fabric gear using the manufacturer's method and product."},
    {"term": "lightning", "definition": "A dangerous electrical discharge during a thunderstorm; when thunder roars, go indoors and wait at least 30 minutes after the last thunder."},
]

EXTRA_TOPIC_GLOSSARY: Dict[str, List[str]] = {
    "radio-weather-alerts": ["NOAA Weather Radio", "weather alert", "forecast"],
    "radio-licensing-channels": ["frequency", "call sign", "authorization"],
    "radio-net-practice": ["net", "call sign", "net control"],
    "first-aid-bleeding-wounds": ["direct pressure", "contamination", "emergency number"],
    "first-aid-breathing-emergency": ["responsiveness", "emergency number", "emergency plan"],
    "first-aid-kit-training-plan": ["emergency plan", "emergency number", "direct pressure"],
    "navigation-pace-distance": ["pace count", "topographic map", "compass bearing"],
    "navigation-terrain-offline-maps": ["contour line", "topographic map", "declination"],
    "navigation-route-drill": ["topographic map", "compass bearing", "emergency plan"],
    "textiles-basic-stitches": ["backstitch", "running stitch", "seam"],
    "textiles-gear-repair": ["patch", "seam", "backstitch"],
    "textiles-care-and-reproofing": ["reproofing", "seam", "patch"],
    "weather-clouds-fronts": ["front", "barometric pressure", "forecast"],
    "weather-severe-safety": ["lightning", "weather alert", "forecast"],
    "weather-observation-log": ["forecast", "barometric pressure", "weather alert"],
}

