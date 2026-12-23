"""Curriculum data batch C: water, toolcraft, animal_care, scavenging, electrical.

This module is data only. ``learning_curriculum`` merges these entries into the
main OffGrid learning catalog and lesson bank.
"""

from __future__ import annotations


def _mc(prompt, options, answer, explanation, hint, xp=12):
    return {"type": "multiple_choice", "prompt": prompt, "options": list(options), "answer": answer, "explanation": explanation, "hint": hint, "xp": xp}


def _sc(prompt, correct, wrong1, wrong2, explanation, hint, xp=12):
    return {"type": "scenario_choice", "prompt": prompt, "options": [correct, wrong1, wrong2], "answer": correct, "explanation": explanation, "hint": hint, "xp": xp}


def _tf(prompt, truth, explanation, hint, xp=10):
    return {"type": "true_false", "prompt": prompt, "options": ["true", "false"], "answer": "true" if truth else "false", "explanation": explanation, "hint": hint, "xp": xp}


def _fb(prompt, accepts, explanation, hint, xp=10):
    items = [str(item).lower() for item in accepts]
    return {"type": "fill_blank", "prompt": prompt, "answer": items[0], "accept": items, "explanation": explanation, "hint": hint, "xp": xp}


def _ord(prompt, correct, explanation, hint, xp=14):
    items = list(correct)
    options = list(reversed(items))
    if options == items:
        options = items[1:] + items[:1]
    return {"type": "order", "prompt": prompt, "options": options, "answer": items, "explanation": explanation, "hint": hint, "xp": xp}


def _final(prompt, correct, wrong1, wrong2, explanation):
    return {"type": "scenario_choice", "prompt": prompt, "options": [correct, wrong1, wrong2], "answer": correct, "explanation": explanation, "hint": "Choose the plan that lowers risk and checks the result."}


def _topic(topic_id, domain, title, summary, why, risk, essential, keywords, safety, prerequisites, estimated_minutes=10):
    return {
        "id": topic_id,
        "domain": domain,
        "title": title,
        "summary": summary,
        "why": why,
        "risk": risk,
        "essential": essential,
        "keywords": list(keywords),
        "safety": list(safety),
        "prerequisites": list(prerequisites),
        "estimated_minutes": estimated_minutes,
        "custom": False,
    }


EXTRA_TOPICS = [
    _topic(
        "water-boiling-disinfection",
        "water",
        "Boil and disinfect unknown water",
        "Use a full rolling boil or approved disinfection, follow local health guidance and keep treated water clean.",
        "Boiling kills germs when it is done right, and chemical disinfection has strict rules that are easy to get wrong.",
        "high",
        5,
        ["rolling boil", "disinfection", "germs", "guidance", "clean container"],
        [
            "Treat unknown water as unsafe. Follow local public-health guidance for boiling or disinfection times and methods.",
            "Boiling and disinfection do not remove harmful chemicals; use another source and stop for advice if you suspect chemical contamination.",
            "Stop and call your local health department or a qualified professional if water looks, smells or tastes unusual or someone becomes ill.",
        ],
        ["water-purification"],
        10,
    ),
    _topic(
        "water-filtration-storage",
        "water",
        "Filter and store water safely",
        "Choose a filter for the germs it claims to remove, then store clean water in covered containers and keep it labeled.",
        "A filter can help with cloudiness and parasites, but only the right filter removes the germs you need to stop.",
        "high",
        4,
        ["filter", "labels", "clean container", "cover", "rotation"],
        [
            "Follow the filter maker's instructions. Most portable filters do not remove viruses or bacteria unless they are labeled to do so.",
            "Store treated water in clean, sanitized containers with tight covers and keep dirty containers away.",
            "Stop and get public-health advice if you think stored water was contaminated or stored in an unsafe container.",
        ],
        ["water-boiling-disinfection"],
        10,
    ),
    _topic(
        "water-source-emergency-plan",
        "water",
        "Water sources and household plan",
        "Map safe water sources, plan how much your household needs and write a simple treatment and storage routine.",
        "A calm plan before an outage stops you from reaching for an unsafe source in a hurry.",
        "high",
        4,
        ["source", "storage", "rotation", "household", "plan"],
        [
            "Use bottled, boiled or properly treated water when tap water may be unsafe. Follow local public-health advice before using any new source.",
            "Use bottled water from a safe source if you suspect fuel, toxic chemicals or radioactive material; never drink contaminated water because treatment will not make it safe.",
            "Stop and call your local health department or emergency services if you cannot find safe water or someone shows signs of illness.",
        ],
        ["water-filtration-storage"],
        12,
    ),
    _topic(
        "toolcraft-choosing-tools",
        "toolcraft",
        "Choose the right hand tool",
        "Match the tool to the material and fastener, check the fit and condition, and refuse a tool that slips or is damaged.",
        "The right tool makes a job safer and easier; the wrong one rounds bolts, cuts hands and wastes energy.",
        "low",
        4,
        ["fit", "material", "inspect", "handle", "size"],
        [
            "Inspect handles, heads and edges before use. Stop and replace or repair a cracked, loose or damaged tool.",
            "Wear eye protection when cutting, hammering or using tools under tension.",
        ],
        ["toolcraft-care"],
        10,
    ),
    _topic(
        "toolcraft-sharpening-edges",
        "toolcraft",
        "Sharpen and protect edges",
        "Understand edge bevels, use a stone or file with steady strokes and test a sharp edge safely on scrap material.",
        "A sharp edge cuts with less force and skips the slipping that causes many hand injuries.",
        "medium",
        4,
        ["whetstone", "bevel", "stroke", "angle", "scrap"],
        [
            "Wear eye and hand protection, keep fingers behind the edge and sharpen on a stable, clear surface.",
            "Stop if an edge is chipped, cracked or beyond your skill; ask a qualified person or replace the tool.",
        ],
        ["toolcraft-choosing-tools"],
        12,
    ),
    _topic(
        "toolcraft-workshop-storage",
        "toolcraft",
        "Set up a dry, labeled tool wall",
        "Plan a dry, labeled storage spot where tools hang or sit so edges stay protected and damp air cannot reach steel.",
        "A labeled, dry tool wall saves time, protects edges and stops moisture from turning tools rusty.",
        "low",
        3,
        ["dry", "label", "rack", "edge", "moisture"],
        [
            "Lift heavy boards and racks with help, and keep sharp edges pointed down or covered.",
            "Keep storage away from damp floors and water sources; do not overload shelves or racks.",
        ],
        ["toolcraft-sharpening-edges"],
        10,
    ),
    _topic(
        "animal-care-water-feed",
        "animal_care",
        "Daily water and feeding routine",
        "Give clean water, species-appropriate food and steady timing, and write the routine where a helper can follow it.",
        "Steady water and feeding prevent most simple animal health problems and stress.",
        "medium",
        4,
        ["clean water", "portion", "routine", "species", "notes"],
        [
            "Ask the owner or a veterinarian for the correct food, portion and timing. Never give human medicine to an animal.",
            "Wash hands after handling animals or their food, and keep feed dry and pest-free.",
            "Stop and call a veterinarian or the owner if an animal stops eating, drinks far less or seems weak.",
        ],
        ["animal-care-basics"],
        10,
    ),
    _topic(
        "animal-care-health-observation",
        "animal_care",
        "Spot illness and biosecurity",
        "Watch appetite, drinking, breathing, movement and behavior, and take simple steps so germs do not spread between animals.",
        "Early observation catches illness early, and clean habits keep one sick animal from infecting the group.",
        "medium",
        4,
        ["observe", "appetite", "breathing", "isolation", "clean"],
        [
            "Call a veterinarian for breathing trouble, sudden behavior change, injury, poisoning or not eating. Use caution with sick or scared animals.",
            "Wash hands, change clothes or footwear when needed and keep new or sick animals apart from healthy ones.",
            "Never give human medicine or guess doses; stop and get veterinary advice.",
        ],
        ["animal-care-water-feed"],
        12,
    ),
    _topic(
        "animal-care-disaster-plan",
        "animal_care",
        "Animal emergency and disaster plan",
        "Write a simple plan with carriers, records, food and water, and a safe place for each animal if you must leave.",
        "Disaster plans often forget animals; a ready carrier and record sheet make a fast move safe for everyone.",
        "medium",
        4,
        ["carrier", "records", "water", "food", "plan"],
        [
            "Keep carriers, food, water and health records where you can grab them quickly. Not all shelters accept animals, so plan another safe place.",
            "Call a veterinarian for injury or illness during an emergency and follow local official instructions.",
            "Stop and ask local emergency services or a veterinarian for help if an animal is injured, panicked or dangerous to handle.",
        ],
        ["animal-care-health-observation"],
        12,
    ),
    _topic(
        "scavenging-tool-and-fastener-rescue",
        "scavenging",
        "Rescue reusable tools and fasteners",
        "Inspect, clean and sort old hand tools and fasteners, and keep only sound pieces that still match their thread and size.",
        "Old tools and fasteners are useful only when they are sound; a cracked handle or chewed thread is a trap.",
        "medium",
        4,
        ["inspect", "rust", "thread", "sort", "label"],
        [
            "Wear gloves and eye protection. Stop and refuse cracked handles, bent or chewed fasteners and any tool that slips.",
            "Do not open unknown batteries, capacitors or pressurized containers; leave them untouched and ask the owner.",
            "Ask the owner before taking anything and obey local disposal rules.",
        ],
        ["scavenging-material-sorting"],
        10,
    ),
    _topic(
        "scavenging-upcycling-project",
        "scavenging",
        "Build with safe salvaged materials",
        "Plan one small useful build from clean, known salvaged material, then cut, join and test it inside safe limits.",
        "A small upcycling project turns safe waste into a useful object and proves your sorting and tool skills.",
        "medium",
        4,
        ["plan", "salvage", "cut", "join", "test"],
        [
            "Wear eye and hand protection, check every piece for cracks or hidden fixings and cut away from your body.",
            "Use salvaged material only for low-risk projects unless it is known safe; do not use it for safety-critical repairs, pressure, load-bearing or food-contact uses.",
            "Stop and get qualified help if a task needs welding, mains power, power tools beyond your skill or a risky cut.",
        ],
        ["scavenging-tool-and-fastener-rescue"],
        12,
    ),
    _topic(
        "electrical-low-voltage-circuits",
        "electrical",
        "Low-voltage circuits and fuses",
        "Build simple battery-powered series and parallel circuits, add a fuse in the right place and test with a multimeter.",
        "Understanding series, parallel and fusing makes small battery projects safe and reliable.",
        "high",
        4,
        ["series circuit", "parallel circuit", "fuse", "low-voltage", "test"],
        [
            "Practice only with battery-powered low-voltage circuits. Never work on live mains wiring, open a service panel or use mains-powered parts.",
            "Use the correct fuse, check voltage and polarity, and stop if a wire, battery or part becomes hot, smells odd or looks damaged.",
            "Stop and call a qualified electrician for any fixed wiring or mains question.",
        ],
        ["electrical-multimeter"],
        12,
    ),
    _topic(
        "electrical-troubleshooting-low-voltage",
        "electrical",
        "Trace a dead low-voltage circuit",
        "Use a multimeter to check voltage, fuse and continuity step by step, then fix and retest only low-voltage battery circuits.",
        "A calm test order finds the failed part without guessing or creating a short circuit.",
        "high",
        4,
        ["multimeter", "continuity", "fuse", "short circuit", "isolate"],
        [
            "Disconnect the battery before touching parts. Work only on low-voltage isolated battery circuits, never on mains or fixed wiring.",
            "Check the meter range, leads and a known source first. Replace blown fuses with the same rating and find the cause.",
            "Stop if anything is swollen, hot, melted or smells burnt; call a qualified electrician for mains or unclear faults.",
        ],
        ["electrical-low-voltage-circuits"],
        12,
    ),
]


EXTRA_LESSONS = {
    "water-boiling-disinfection": {
        "story": "After a storm the tap runs but the water looks cloudy, and a boil-water notice is active. You have a pot, a stove and two clean jars.",
        "hook": "What makes boiled water safe, and what does boiling not fix?",
        "objectives": [
            "Follow local public-health guidance for a full rolling boil.",
            "Explain why cloudy water is filtered or settled first.",
            "Name one contaminant that boiling cannot remove.",
        ],
        "steps": [
            _mc("A boil-water notice is active. How long does CDC guidance say to boil clear water at normal elevation?", ["1 minute at a full rolling boil", "10 seconds total", "Until the water is warm"], "1 minute at a full rolling boil", "CDC guidance: bring clear water to a full rolling boil for 1 minute, or 3 minutes above 6,500 feet, then let it cool.", "Look for the short time that keeps a full rolling boil."),
            _tf("Boiling water makes it safe to drink even if it contains fuel or harmful chemicals.", False, "Boiling kills germs but does not remove harmful chemicals; use another source and stop for advice.", "Think about what heat can and cannot remove."),
            _ord("Put the safe boiling steps for unknown water in order.", ["Filter or settle cloudy water", "Bring clear water to a full rolling boil", "Cool and store in a clean, covered container"], "Cloudy water is cleared first, then boiling kills germs, then clean storage stops recontamination.", "Clear the water before you boil it."),
            _sc("You have no stove and clear water from an unknown source. What is the safest next step?", "Follow your health department's disinfection directions exactly, using only a disinfectant approved for drinking water", "Add a random splash of any cleaner and drink it", "Skip treatment because the water looks clear", "Disinfection amounts and contact time depend on the product and local guidance; get exact directions from official health sources.", "Choose the option that points to official instructions."),
        ],
        "order": ["Filter or settle cloudy water", "Bring clear water to a full rolling boil", "Cool and store in a clean, covered container"],
        "final": _final("Where should you get the exact time and method for disinfecting unknown water?", "Current directions from your local health department or CDC", "A number remembered from a video with no source", "Whatever drops make the water smell stronger", "Health departments give tested, local directions for boiling and disinfection."),
        "principles": ["Clear water can still carry germs.", "Follow official guidance for rolling boil and disinfection times.", "Boiling does not remove harmful chemicals."],
    },
    "water-filtration-storage": {
        "story": "Your filter and three clean jars sit on the kitchen table before a road trip. You want water that stays safe for days.",
        "hook": "What does a filter remove, and how do you keep treated water clean?",
        "objectives": [
            "Check what germs a filter is labeled to remove.",
            "Decide when filtered water still needs disinfection.",
            "Store treated water in clean, covered, labeled containers.",
        ],
        "steps": [
            _mc("You plan to filter backcountry water. Which claim should you check on the filter label?", ["That it is labeled to remove the germs you are worried about", "That the water becomes safe after one squeeze", "That the filter removes all chemicals"], "That it is labeled to remove the germs you are worried about", "Most portable filters do not remove viruses or bacteria unless labeled to do so; check the maker's claims and instructions.", "Read what the label promises to remove."),
            _tf("Storing treated water in a clean container with a tight cover keeps it safer.", True, "A clean, covered container stops dust, hands and flies from contaminating water again.", "Think about what can fall into an open jar."),
            _ord("Put the filter-and-store steps for a portable water filter in order.", ["Read the filter label and instructions", "Filter clear water and follow any extra treatment guidance", "Store in a clean, covered, labeled container"], "Knowing what the filter removes tells you if more treatment is needed before clean storage.", "Read the label before you filter."),
            _sc("A jar of treated water has been sitting in the sun with no lid for a day. What do you do?", "Treat it as unsafe and use a clean, covered container for water you plan to drink", "Drink it because it was treated yesterday", "Pour it back through the filter once and share it", "Treated water can be recontaminated by dust, hands or flies; clean covered storage protects it.", "Choose the cautious answer for open stored water."),
        ],
        "order": ["Read the filter label and instructions", "Filter clear water and follow any extra treatment guidance", "Store in a clean, covered, labeled container"],
        "final": _final("Which plan keeps filtered water safe for a household emergency?", "Use a filter labeled for the germs present, disinfect if needed, and store in clean covered labeled containers", "Filter cloudy water once and leave it open on the counter", "Store clean and dirty containers together to save space", "Filter choice, correct treatment and clean covered storage all matter."),
        "principles": ["Check what a filter is labeled to remove.", "Filtered water may still need disinfection.", "Store treated water in clean, covered containers."],
    },
    "water-source-emergency-plan": {
        "story": "The household has one day of bottled water left and the road may close. You need a simple written plan, not a scramble.",
        "hook": "Which water sources are safe, and how will you keep water clean day after day?",
        "objectives": [
            "List safe water sources and a daily household amount.",
            "Recognize water that treatment cannot make safe.",
            "Write a storage and rotation schedule with health contacts.",
        ],
        "steps": [
            _mc("Ready.gov advises storing at least how much water per person per day for an emergency kit?", ["One gallon per person per day for several days", "One cup per person per day", "None if you have a filter"], "One gallon per person per day for several days", "Ready.gov recommends at least one gallon of water per person per day for several days for drinking and sanitation; needs vary with heat, health and activity.", "Think in gallons per person per day."),
            _tf("Water contaminated with fuel or toxic chemicals can be made safe by boiling it.", False, "Boiling, disinfection and most filters do not remove harmful chemicals; find another source and follow local health advice.", "Think about a fuel smell that heat will not remove."),
            _ord("Put the household water plan steps in order.", ["List safe water sources and local health contacts", "Set a daily water amount per person and write a rotation schedule", "Store and label clean water and check it against the schedule"], "A source list and a written amount come before storing and rotating water.", "Know where safe water comes from first."),
            _sc("The tap water smells like fuel after a flood. What is the safest choice?", "Do not drink or use it; use bottled water and call your local health department or emergency services", "Boil it twice and drink it", "Run it through a cloth and taste a little", "Some chemicals cannot be removed by boiling or filters, and a fuel smell is a warning sign. Use bottled water and get official advice.", "Choose the option that avoids the chemical completely."),
        ],
        "order": ["List safe water sources and local health contacts", "Set a daily water amount per person and write a rotation schedule", "Store and label clean water and check it against the schedule"],
        "final": _final("A storm warning says water may be out for several days. Which plan fits the household water guide?", "Store at least one gallon per person per day for several days, label dates and rotate, and keep health department contacts ready", "Fill every container from a creek with no plan or treatment", "Keep one small bottle and trust a filter", "Ready.gov guidance plus a written source and rotation plan covers the household."),
        "principles": ["Plan at least one gallon per person per day for several days.", "Never treat water that may hold fuel or toxic chemicals.", "Keep local health contacts in your plan."],
    },
    "toolcraft-choosing-tools": {
        "story": "A loose shelf bracket and a rounded bolt wait in the shed. Two wrenches, one loose and one snug, lie beside them.",
        "hook": "How do you pick the tool that will not slip?",
        "objectives": [
            "Match a tool to the fastener or material.",
            "Inspect a tool for damage before use.",
            "Test the fit by hand before applying force.",
        ],
        "steps": [
            _mc("A hex bolt head keeps slipping. Which change is the safest for choosing tools?", ["Use the wrench or socket that fits the bolt flats snugly", "Use the loosest adjustable wrench in the box", "Cover the bolt with glue and try again"], "Use the wrench or socket that fits the bolt flats snugly", "A snug fit grips the flats and lowers the chance of slipping and skinning your knuckles.", "Pick the option with the tightest fit."),
            _tf("A cracked handle can be fine for a quick job if it still turns a bolt once.", False, "A cracked handle can break under force; stop and replace or repair the tool.", "Think about a handle snapping while you pull."),
            _ord("Put the tool choice steps for a stubborn bolt in order.", ["Name the job and the fastener or material", "Choose a tool that fits snugly and inspect it for damage", "Wear eye protection and apply steady force away from your body"], "Naming the job, choosing the right fit and then using safe force keeps the task controlled.", "Decide what the job needs before picking a tool."),
            _sc("You cannot find the right size driver for a screw. What is the best move?", "Find the correct size or a rated replacement; do not force a wrong tip that chews the screw", "Use the tip of a knife and push harder", "Grind the screw flat with the wrong tool while holding it in your hand", "A wrong tip slips and damages the screw; the right size costs less than an injury.", "Choose the option that avoids a slipping tool."),
        ],
        "order": ["Name the job and the fastener or material", "Choose a tool that fits snugly and inspect it for damage", "Wear eye protection and apply steady force away from your body"],
        "final": _final("You have a choice of three wrenches for one hex bolt. What is the safest plan for choosing a hand tool?", "Pick the snug-fitting, undamaged wrench, put on eye protection and test the fit by hand before pulling", "Pick the longest wrench and force it if it slips", "Pick the wrench with the most rust because it has more grip", "Fit, condition and steady force matter more than force alone."),
        "principles": ["Match the tool to the material and fastener.", "Refuse cracked, loose or damaged tools.", "Check the fit by hand before applying force."],
    },
    "toolcraft-sharpening-edges": {
        "story": "A dull garden hoe and a kitchen knife with a rolled edge sit beside a whetstone. You want a safe edge, not a sliced thumb.",
        "hook": "What makes an edge sharp, and how do you test it safely?",
        "objectives": [
            "Describe what a bevel is on a cutting edge.",
            "Sharpen a sound, dull edge with steady strokes.",
            "Test an edge safely on scrap material.",
        ],
        "steps": [
            _mc("What is a bevel on a sharpened edge?", ["The angled surface that slopes down to the cutting edge", "The handle grip of the tool", "The rust patch on the flat of the blade"], "The angled surface that slopes down to the cutting edge", "Sharpening removes material to restore the bevel angle so the edge cuts cleanly.", "Think about the sloping part near the edge."),
            _tf("It is safe to test a sharpened blade by running a finger along the edge.", False, "Use a safer check such as cutting scrap paper or checking the reflection; never run a finger along an edge.", "Think about a safer way to test sharpness."),
            _ord("Put the hand sharpening steps for a dull hoe blade in order.", ["Clean and dry the tool and secure it", "Draw the edge across the whetstone at the maker's angle", "Wipe the blade and test on scrap material"], "A clean, secured tool is sharpened first and then tested on scrap material.", "Prepare the tool before sharpening."),
            _sc("You need to sharpen a kitchen knife that has a deep chip in the blade. What is the safest choice?", "Set it aside for a qualified person or replace it; practice sharpening only on sound, dull edges", "Grind the chip out fast on a wheel while holding the blade in your hand", "Press the blade hard against a loose stone on the counter", "Deep chips need grinding past the notch and can overheat; a beginner should stop for help.", "Choose the option that stops for qualified help."),
        ],
        "order": ["Clean and dry the tool and secure it", "Draw the edge across the whetstone at the maker's angle", "Wipe the blade and test on scrap material"],
        "final": _final("A chipped knife blade has a deep notch near the tip. What is the safest next step for edge care?", "Stop and have a qualified person repair it or replace the tool; practice sharpening only on sound, dull edges", "Grind hard on a spinning wheel while holding the blade in your hand", "Use the chipped blade for prying and keep going", "Deep chips need grinding past the notch and can overheat; a beginner should stop for help."),
        "principles": ["Restore the bevel with steady strokes.", "Test sharp edges on scrap material only.", "Stop for chips, cracks or unclear angles."],
    },
    "toolcraft-workshop-storage": {
        "story": "Saws, chisels and pliers sit in a damp bucket on the shed floor. A dry wall, a rack and a marker are ready to make a better home for them.",
        "hook": "What storage plan keeps edges safe and steel dry?",
        "objectives": [
            "Choose dry storage that protects tool edges.",
            "Label fixed spots for each tool.",
            "Lift heavy racks and use safe steps.",
        ],
        "steps": [
            _mc("Which storage choice best protects a steel chisel from rust?", ["Hang it dry with the edge covered and off the damp floor", "Leave it in a wet bucket with soil on the edge", "Pile it under a leaky window"], "Hang it dry with the edge covered and off the damp floor", "Dry storage and a covered edge protect steel from moisture and damage.", "Choose the spot away from water."),
            _tf("Labeling tool storage spots makes it faster to return a tool to the right place.", True, "Clear labels and fixed spots save time and stop tools from being lost or mixed with damaged ones.", "Think about finding a tool in a hurry."),
            _ord("Put the tool wall setup steps in order.", ["Sort tools by type and check each one for damage", "Choose a dry spot and fix a rack or shelves at a safe height", "Hang or place tools with edges protected and add clear labels"], "Check and sort tools before fixing storage and labeling each spot.", "Sort before you build the rack."),
            _sc("A rack is too heavy for one person to lift. What do you do?", "Ask a helper to lift it and use a step stool safely, or choose a smaller rack", "Stand on a wobbling chair and pull it up alone", "Balance it on nails driven into a loose board", "Heavy racks and unstable ladders cause falls; get help and keep the space clear.", "Choose the option that avoids a fall."),
        ],
        "order": ["Sort tools by type and check each one for damage", "Choose a dry spot and fix a rack or shelves at a safe height", "Hang or place tools with edges protected and add clear labels"],
        "final": _final("Your shed floor floods each spring. Which storage plan keeps hand tools safe and dry?", "Put a dry wall rack above flood level, protect edges, label spots and keep a light oil on pivots", "Leave tools on the floor so water can drain off them", "Store wet tools in a sealed box so rust stays inside", "Dry storage, clear labels and a bit of oil keep tools safe for years."),
        "principles": ["Store tools dry and off damp floors.", "Protect edges and lift heavy racks with help.", "Label fixed spots for each tool."],
    },
    "animal-care-water-feed": {
        "story": "A neighbor leaves you in charge of a calm dog and three hens for the weekend. A written feed plan and a fresh water bucket wait on the table.",
        "hook": "What does a safe daily animal routine include?",
        "objectives": [
            "Provide clean water and species-appropriate food on a steady schedule.",
            "Follow the owner or veterinarian for amounts and medicine rules.",
            "Write the routine so a helper can follow it.",
        ],
        "steps": [
            _mc("What belongs in a daily animal routine?", ["Fresh clean water, the correct species-appropriate food and a quick check of behavior", "Whatever food is in the cupboard and one pat on the head", "Human medicine mixed into the food to keep them calm"], "Fresh clean water, the correct species-appropriate food and a quick check of behavior", "Clean water, the right food and a daily check are the basics for every animal.", "Choose the answer that covers water, food and a health check."),
            _tf("Human medicine can be given to a dog or chicken if the label is hard to read and you guess a small amount.", False, "Human medicine can poison animals; never give it or guess amounts. Ask a veterinarian.", "Think about medicine made for a different body."),
            _ord("Put the daily feeding routine for the dog and hens in order.", ["Check and refill clean water", "Measure the correct food for each animal", "Wash hands and note anything unusual in the log"], "Water first, then measured food, then clean hands and notes.", "Start with clean water."),
            _sc("The dog seems tired and will not eat its breakfast. What is the best step for the feeding routine?", "Note what you see, keep clean water available and call the owner or a veterinarian", "Add a human pain tablet to the food", "Force-feed the dog and wait two days", "Not eating and low energy need expert advice; never give human medicine.", "Choose the option that gets expert advice."),
        ],
        "order": ["Check and refill clean water", "Measure the correct food for each animal", "Wash hands and note anything unusual in the log"],
        "final": _final("You are unsure how much to feed the dog. What is the best step for the feeding routine?", "Follow the owner's written amounts and timing, provide clean water and call a veterinarian if the dog seems ill", "Guess the portion from the picture on the bag", "Skip feeding and wait until the owner returns", "Exact instructions and clean water keep feeding safe and steady."),
        "principles": ["Clean water and the right food every day.", "Never give human medicine or guess a dose.", "Write the routine so a helper can follow it."],
    },
    "animal-care-health-observation": {
        "story": "One hen stands alone with ruffled feathers and does not come to feed. The other hens act normal.",
        "hook": "Which changes tell you an animal needs expert help?",
        "objectives": [
            "Watch appetite, drinking, breathing, movement and behavior.",
            "Use simple biosecurity steps to slow the spread of germs.",
            "Call a veterinarian for warning signs.",
        ],
        "steps": [
            _mc("Which sign most clearly needs a veterinarian for a pet or poultry?", ["Breathing trouble, sudden weakness or not eating", "A short afternoon rest in the sun", "A normal morning stretch"], "Breathing trouble, sudden weakness or not eating", "Breathing trouble, sudden behavior change and not eating are warning signs; call a veterinarian.", "Pick the signs that are clearly not normal."),
            _tf("Keeping a new or sick animal apart from healthy ones helps stop germs from spreading.", True, "Isolation and clean hands are simple biosecurity habits that slow the spread of illness.", "Think about how germs move between animals."),
            _ord("Put the illness observation steps for the group in order.", ["Watch eating, drinking, breathing and movement", "Move a sick animal to a separate clean space if safe", "Call the owner or a veterinarian and wash your hands"], "Observe first, separate safely if you can, then get advice and clean up.", "Look before you move an animal."),
            _sc("A scared rooster is cornered in a small pen. What is the safest way to observe it?", "Give it space, dim the light and call the owner or a veterinarian for advice before handling", "Grab it quickly with bare hands and check its wings by force", "Ignore it and move the other hens into the same pen", "Scared animals can injure people and themselves; calm space and expert advice lower stress and risk.", "Choose the calm option with expert advice."),
        ],
        "order": ["Watch eating, drinking, breathing and movement", "Move a sick animal to a separate clean space if safe", "Call the owner or a veterinarian and wash your hands"],
        "final": _final("A cat is sneezing often and has stopped eating since yesterday. What is the best plan for health observation?", "Keep it warm and quiet, keep it apart from other cats, and call a veterinarian for advice", "Give half a human cold tablet and wait a week", "Let it share bowls with healthy cats to build immunity", "Not eating and illness need veterinary advice; separate dishes and clean hands lower spread."),
        "principles": ["Observe appetite, water, breathing and behavior daily.", "Keep sick and new animals apart.", "Call a veterinarian for warning signs."],
    },
    "animal-care-disaster-plan": {
        "story": "A storm watch is issued and the household may need to leave by morning. The dog carrier is behind boxes in the shed and the health records are in a drawer.",
        "hook": "What will you grab for the animals if you must leave fast?",
        "objectives": [
            "List carriers, supplies and records for each animal.",
            "Find a backup place that accepts animals.",
            "Practice one calm carry or leash drill.",
        ],
        "steps": [
            _mc("Which item belongs in an animal disaster plan?", ["A carrier or leash, food and water, and a copy of health records", "Only a favorite toy", "A loose bag of feed with no label"], "A carrier or leash, food and water, and a copy of health records", "Carriers, supplies and records help you move safely and prove vaccinations or care history.", "Choose the option that covers moving, feeding and records."),
            _tf("Every public shelter accepts pets, so you do not need a backup plan for animals.", False, "Many shelters do not accept animals; ask where pets can go and plan a backup place and supplies.", "Think about a shelter with no animal space."),
            _ord("Put the animal disaster plan steps in order.", ["List each animal, its carrier, food and records", "Find a safe place for animals that cannot come with you", "Pack a grab bag and practice one short carry or leash drill"], "Know what each animal needs and where it can go before packing and practicing.", "Make the animal list first."),
            _sc("The storm is close and you have two minutes to leave. What is the safest animal move?", "Take the packed carrier, food, water and health records, and use the planned backup place", "Let the animals loose outside and hope they find shelter", "Carry a scared dog under one arm while driving one-handed", "Use the grab bag, carrier and plan you prepared, and ask for help with a panicked animal.", "Choose the option that uses the prepared plan."),
        ],
        "order": ["List each animal, its carrier, food and records", "Find a safe place for animals that cannot come with you", "Pack a grab bag and practice one short carry or leash drill"],
        "final": _final("You must leave in one hour and a panicked cat will not enter its carrier. What is the safest choice?", "Give it a quiet closed room, call the owner or a veterinarian for advice and use a calm, safe carrier method", "Chase it through the house and grab it by the tail", "Leave it loose outside and hope it returns", "Panic makes animals faster and can hurt people; get help and move calmly."),
        "principles": ["Pack carriers, food, water and records.", "Plan a backup place that accepts animals.", "Practice a calm short drill."],
    },
    "scavenging-tool-and-fastener-rescue": {
        "story": "A box of old shed tools holds a loose-headed hammer, two rusty saws and a jar of mixed bolts.",
        "hook": "Which salvaged tools and fasteners are worth keeping?",
        "objectives": [
            "Inspect salvaged tools and fasteners for damage.",
            "Clean, dry and sort sound pieces.",
            "Leave unknown containers untouched.",
        ],
        "steps": [
            _mc("Which salvaged tool should you refuse to reuse?", ["A hammer with a cracked handle", "A dry screwdriver with a sturdy handle", "A clean metal shelf bracket"], "A hammer with a cracked handle", "A cracked handle can snap under force; set it aside and do not use it.", "Pick the tool with a broken part."),
            _tf("If a salvaged bolt starts hard in a matching nut, forcing it can still be safe if it is rusty.", False, "A hard start means the thread or size is wrong; forcing it damages both parts and can shear the head later.", "Think about chewed threads."),
            _ord("Put the tool and fastener rescue steps in order.", ["Check each piece for cracks, bends and chewed threads", "Clean and dry the sound pieces", "Sort by size or thread and label the container"], "Check first, clean next, then sort and label the pieces you keep.", "Inspect before cleaning and sorting."),
            _sc("A glass jar of unknown liquid sits near the tool box. What is the safest step?", "Leave it closed, tell the owner and keep it away from the tools you plan to use", "Open it to see if it cleans rust", "Pour it into the garden and wash the jar", "Unknown liquids can be toxic, flammable or corrosive; never open or pour them without identification.", "Do not open what you cannot identify."),
        ],
        "order": ["Check each piece for cracks, bends and chewed threads", "Clean and dry the sound pieces", "Sort by size or thread and label the container"],
        "final": _final("You want to keep a salvaged wrench that has light surface rust and no cracks. What is the best plan?", "Clean and dry it, check it for cracks, add a little oil and test its fit on a matched bolt", "Use it as it is with a cracked extension bar for extra force", "Soak it in water until the rust floats off", "Light surface rust is manageable; cracks, bends and wrong fits are not."),
        "principles": ["Inspect and refuse cracked or bent pieces.", "Clean, dry and oil sound tools.", "Match and label fasteners by size and thread."],
    },
    "scavenging-upcycling-project": {
        "story": "A pile of dry pallet boards, sturdy brackets and clean screws waits beside the shed. You want one small, useful build.",
        "hook": "How do you turn salvaged material into a safe, useful object?",
        "objectives": [
            "Choose sound, dry salvaged material for a small build.",
            "Plan cuts and joins with eye and hand protection.",
            "Test the finished object gently before use.",
        ],
        "steps": [
            _mc("Which salvaged material is a safe choice for a simple shelf?", ["Dry, sound boards with no cracks and known screws", "A board with deep rot and hidden nails", "A damp board with an unknown stain"], "Dry, sound boards with no cracks and known screws", "Known, sound, dry material is safer to cut and join than rotten or stained pieces.", "Choose the clean, dry wood."),
            _tf("Salvaged wood is fine for a load-bearing safety repair without checking its condition.", False, "Hidden rot, old fixings or cracks can fail under load; safety-critical repairs need known, rated material.", "Think about weight on a weak board."),
            _ord("Put the safe upcycling build steps in order.", ["Pick one small project and check each piece for damage", "Plan the cuts, remove hidden nails and wear eye protection", "Join with matched screws, test gently and fix any wobble"], "Check the material before cutting, then join and test the finished build.", "Inspect the pile before you cut."),
            _sc("You find a loose nail hidden in a pallet board you plan to cut. What do you do first?", "Wear eye protection, pull the nail with the right tool and check for more hidden fixings", "Cut quickly and hope the blade misses the nail", "Leave the nail in and hit the board with your hand to test it", "Hidden nails damage tools and throw chips; remove them before cutting.", "Choose the option that removes the hidden hazard first."),
        ],
        "order": ["Pick one small project and check each piece for damage", "Plan the cuts, remove hidden nails and wear eye protection", "Join with matched screws, test gently and fix any wobble"],
        "final": _final("You find a stained sheet of plywood with unknown glue and a broken bracket for a wall shelf. What is the safest plan?", "Set aside the stained piece and broken bracket, and build only with clean, sound material", "Sand the stain while breathing the dust and use the broken bracket anyway", "Hang a heavy shelf with two bent screws and no test", "Unknown stains and bent parts are not safe; test every build gently."),
        "principles": ["Choose sound, known salvaged material.", "Remove hidden fixings and wear eye protection.", "Test the finished build gently."],
    },
    "electrical-low-voltage-circuits": {
        "story": "Two AA batteries, a small LED and a fuse holder sit on a dry bench. You want the LED to light without overheating anything.",
        "hook": "Why does a fuse belong in a small battery circuit?",
        "objectives": [
            "Explain what a fuse does in a low-voltage circuit.",
            "Compare series and parallel paths.",
            "Test a battery circuit safely with a multimeter.",
        ],
        "steps": [
            _mc("What is a fuse for in a low-voltage circuit?", ["It opens the circuit if current gets too high", "It makes the battery voltage higher", "It stores power for later"], "It opens the circuit if current gets too high", "A fuse is a deliberate weak point that melts when current is too high, helping prevent overheating and fire.", "Think about a safety part that gives way."),
            _tf("A parallel circuit gives each branch its own path to the battery, while a series circuit shares one path.", True, "In a parallel circuit each branch has its own path; in a series circuit the same current passes through every part in one path.", "Picture one path versus branches."),
            _ord("Put the low-voltage LED circuit build steps in order.", ["Check the battery voltage and LED rating", "Wire the LED with a fuse in series on one leg", "Test with the multimeter and feel for heat"], "Check the parts, wire with a fuse, then test and check for heat.", "Check ratings before connecting."),
            _sc("You want to test a lamp circuit that plugs into the wall. What should you do?", "Do not open or test mains circuits; choose a battery project or call a qualified electrician", "Unplug it and probe inside the wall socket", "Wet your fingers to feel for current", "Mains voltage can kill; beginners practice only with battery circuits and leave fixed wiring to a qualified electrician.", "Choose the option that stays low-voltage."),
        ],
        "order": ["Check the battery voltage and LED rating", "Wire the LED with a fuse in series on one leg", "Test with the multimeter and feel for heat"],
        "final": _final("A battery LED project has a fuse holder and two wires. Which setup is safest to try first?", "Check voltage and LED rating, add the fuse in series, connect on a dry bench and test with a meter", "Connect the battery straight to the LED with bare wire and no fuse", "Use a car battery because more power makes a brighter test", "Match voltage, fuse the circuit and test on a dry, unpowered bench first."),
        "principles": ["Practice only with battery-powered low-voltage circuits.", "Put a fuse in series and match voltage.", "Never touch mains wiring; call a qualified electrician."],
    },
    "electrical-troubleshooting-low-voltage": {
        "story": "A small battery lamp that worked yesterday is dark today. You have a multimeter, a spare fuse and the lamp on a dry bench.",
        "hook": "In what order do you trace a dead low-voltage circuit?",
        "objectives": [
            "Disconnect the battery before touching a circuit.",
            "Check the fuse and test continuity with a multimeter.",
            "Fix the cause and never bypass a fuse.",
        ],
        "steps": [
            _mc("Before touching parts of a dead low-voltage battery circuit, what should you do first?", ["Disconnect the battery and check the meter on a known source", "Turn on a wall switch to test the lamp", "Wet a cloth and wipe the circuit board"], "Disconnect the battery and check the meter on a known source", "Disconnecting the battery removes power, and a known-source check shows the meter is working before you trust its readings.", "Remove power before touching parts."),
            _tf("A meter reading zero always proves a circuit has no voltage.", False, "A wrong range, bad lead or blown fuse can show zero on a live circuit; verify the meter and disconnect the battery first.", "Think about a meter that is set up wrong."),
            _ord("Put the low-voltage fault tracing steps in order.", ["Disconnect the battery and inspect for heat, damage or smell", "Check the fuse and test continuity with the meter", "Find and fix the fault, replace the fuse with the same rating and retest"], "Remove power and look for damage, test the fuse and paths, then fix the cause and retest.", "Disconnect power and look for damage first."),
            _sc("You find a fuse that is blown and the battery pack is warm. What is the safest step?", "Stop, disconnect the battery when safe, keep it away from fuel and get advice; do not just swap the fuse and retry", "Use a higher-rated fuse so it will not blow again", "Short the fuse holder with a nail to test", "A warm battery and blown fuse are warning signs; replacing with a higher fuse or a nail defeats safety and can cause fire.", "Treat heat as a warning sign."),
        ],
        "order": ["Disconnect the battery and inspect for heat, damage or smell", "Check the fuse and test continuity with the meter", "Find and fix the fault, replace the fuse with the same rating and retest"],
        "final": _final("A low-voltage LED strip is dark and a fuse is intact. What is the best next step?", "Disconnect the battery, check connections and test voltage and continuity step by step on the low-voltage side", "Probe the wall outlet for comparison", "Bypass the fuse with wire and see if it lights", "Isolate, check the fuse and connections, and test step by step; never bypass a fuse."),
        "principles": ["Disconnect the battery before touching parts.", "Verify the meter and check the fuse first.", "Never bypass a fuse or touch mains wiring."],
    },
}


EXTRA_CURRICULUM = {
    "water-boiling-disinfection": {
        "level_goal": "Use a rolling boil or official disinfection directions for unknown water.",
        "practice": "Write a boil-water card with the rolling boil time and clean storage steps.",
        "check": "State the CDC rolling boil time and one thing boiling cannot remove.",
        "project": "Make a household boil-water and disinfection card from local health department guidance.",
        "payoff": "You can make unknown water safer when you have a heat source and official guidance.",
        "review_prompts": ["How long do you boil clear water at normal elevation?", "Which contaminants does boiling not remove?"],
        "source_ids": ["cdc-healthy-water", "who-water", "epa-drinking-water"],
    },
    "water-filtration-storage": {
        "level_goal": "Pick a filter for the germs it is labeled to remove and store water cleanly.",
        "practice": "Read one filter label and list what it removes and what it does not.",
        "check": "Name one germ most portable filters do not remove unless labeled to.",
        "project": "Set up a clean covered water jar with a label and date for an emergency supply.",
        "payoff": "You can filter and store water without recontaminating it.",
        "review_prompts": ["What should you check on a filter label?", "How does covered storage protect treated water?"],
        "source_ids": ["cdc-healthy-water", "who-water", "epa-drinking-water"],
    },
    "water-source-emergency-plan": {
        "level_goal": "Write a household water plan with safe sources, amounts and rotation.",
        "practice": "List your household water amount for three days and mark a storage spot.",
        "check": "Explain what to do with water that smells like fuel.",
        "project": "Build a one-page water plan with local health contacts and a rotation date.",
        "payoff": "You can plan and rotate safe water for your household.",
        "review_prompts": ["How much water does Ready.gov recommend per person per day?", "Why is a fuel smell a stop sign?"],
        "source_ids": ["cdc-healthy-water", "epa-drinking-water", "ready-kit"],
    },
    "toolcraft-choosing-tools": {
        "level_goal": "Choose a snug, undamaged hand tool and check the fit before force.",
        "practice": "Match three wrenches to three bolts and test each fit by hand.",
        "check": "Say why a crack in a handle means the tool is refused.",
        "project": "Make a one-page tool fit guide for your most-used hand tools.",
        "payoff": "You can pick the right hand tool and avoid slips.",
        "review_prompts": ["How do you know a wrench fits a bolt?", "What do you do with a cracked handle?"],
        "source_ids": ["osha-hand-tools", "extension-cooperative"],
    },
    "toolcraft-sharpening-edges": {
        "level_goal": "Restore a sound edge bevel and test it without touching the edge.",
        "practice": "Secure a dull hoe and practice slow strokes on a whetstone.",
        "check": "Describe a bevel and a safe way to test sharpness.",
        "project": "Sharpen one sound garden tool and store it with the edge protected.",
        "payoff": "You can sharpen and test a dull edge safely.",
        "review_prompts": ["What is a bevel?", "How should you test a sharpened edge?"],
        "source_ids": ["osha-hand-tools", "cdc-niosh"],
    },
    "toolcraft-workshop-storage": {
        "level_goal": "Set up dry, labeled storage that protects tool edges.",
        "practice": "Sketch a dry tool wall with labeled spots for five tools.",
        "check": "Name two ways damp storage damages tools.",
        "project": "Hang one dry, labeled rack and move your hand tools onto it.",
        "payoff": "You can organize a dry tool wall that keeps tools safe and easy to find.",
        "review_prompts": ["Why store tools off damp floors?", "Why label fixed tool spots?"],
        "source_ids": ["osha-hand-tools", "extension-cooperative"],
    },
    "animal-care-water-feed": {
        "level_goal": "Run a steady daily water and feeding routine with clean hands.",
        "practice": "Write a feed and water card for one animal using owner or vet amounts.",
        "check": "Name two things that never go in an animal feeding routine.",
        "project": "Create a one-week care log for a pet or poultry and fill in three days.",
        "payoff": "You can follow a safe daily feeding and water routine.",
        "review_prompts": ["What are the daily animal basics?", "Why never give human medicine?"],
        "source_ids": ["usda-aphis", "avma-pet-care", "extension-cooperative"],
    },
    "animal-care-health-observation": {
        "level_goal": "Observe warning signs and use simple biosecurity habits.",
        "practice": "Watch one animal for five minutes and note food, water, breathing and movement.",
        "check": "List two warning signs that need a veterinarian.",
        "project": "Set up a simple observation log and a separate sick-animal space plan.",
        "payoff": "You can spot illness early and slow the spread of germs.",
        "review_prompts": ["Which health changes need a vet call?", "What is one biosecurity habit?"],
        "source_ids": ["avma-pet-care", "cdc-healthy-pets", "usda-aphis"],
    },
    "animal-care-disaster-plan": {
        "level_goal": "Prepare a carrier, record and supply plan for animals in an emergency.",
        "practice": "Pack a small animal grab bag with records, food and a leash or carrier.",
        "check": "Name one reason a backup animal place is needed.",
        "project": "Write an animal disaster sheet and practice one calm carrier or leash drill.",
        "payoff": "You can move animals safely when an emergency forces you out.",
        "review_prompts": ["What goes in an animal grab bag?", "What if a shelter will not take pets?"],
        "source_ids": ["usda-aphis", "cdc-healthy-pets", "ready-kit"],
    },
    "scavenging-tool-and-fastener-rescue": {
        "level_goal": "Inspect, clean and sort salvaged tools and fasteners safely.",
        "practice": "Sort a jar of mixed bolts by thread and size by hand.",
        "check": "Name one salvaged item you must refuse to reuse.",
        "project": "Rescue and label one jar of sound fasteners and one clean hand tool.",
        "payoff": "You can turn a mixed scrap box into a safe, labeled supply of tools and fasteners.",
        "review_prompts": ["How do you check a salvaged bolt fits?", "What do you do with an unknown liquid?"],
        "source_ids": ["osha-hand-tools", "cdc-niosh"],
    },
    "scavenging-upcycling-project": {
        "level_goal": "Plan, build and test one small object from sound salvaged material.",
        "practice": "Choose three sound boards and mark one safe cut line.",
        "check": "Explain why stained or rotten wood is left out of a build.",
        "project": "Build one small shelf or storage box from clean salvaged material and test it gently.",
        "payoff": "You can turn safe waste into a useful tested object.",
        "review_prompts": ["Which salvaged material is safe for a build?", "What do you do before joining salvaged wood?"],
        "source_ids": ["epa-recycling", "osha-hand-tools"],
    },
    "electrical-low-voltage-circuits": {
        "level_goal": "Build and test a fused battery circuit with series and parallel paths.",
        "practice": "Draw one series and one parallel path for two LEDs.",
        "check": "Say what a fuse does and why a mains socket is off limits.",
        "project": "Build a fused battery LED lamp on a dry bench and test it with a multimeter.",
        "payoff": "You can wire a safe low-voltage circuit with a fuse.",
        "review_prompts": ["What does a fuse do?", "How does a parallel circuit differ from a series circuit?"],
        "source_ids": ["osha-electrical", "doe-energy-saver"],
    },
    "electrical-troubleshooting-low-voltage": {
        "level_goal": "Trace a low-voltage fault in a safe test order and retest.",
        "practice": "Disconnect a battery pack and test one fuse for continuity.",
        "check": "Name the first step before touching a dead battery circuit.",
        "project": "Find and fix one low-voltage lamp fault and write the test order you used.",
        "payoff": "You can trace and fix a low-voltage fault without guessing or bypassing safety parts.",
        "review_prompts": ["Why check the meter on a known source?", "Why must you never bypass a fuse?"],
        "source_ids": ["osha-electrical", "doe-energy-saver"],
    },
}


EXTRA_FIELD_TASKS = {
    "water-boiling-disinfection": {
        "title": "Write a rolling-boil and disinfection card",
        "steps": [
            "Write the rolling boil time for your elevation from local health guidance.",
            "List one thing boiling cannot remove and where to find another water source.",
            "Add clean container and cool-before-use reminders to the card.",
        ],
        "tools": ["Notebook", "Pen", "Local health department printout"],
    },
    "water-filtration-storage": {
        "title": "Read a filter label and pack clean storage jars",
        "steps": [
            "Read a filter label and list the germs it says it removes.",
            "Note whether the label says the filter removes viruses or chemicals.",
            "Wash and dry two covered jars and write a label with a date.",
        ],
        "tools": ["Water filter or label", "Clean jars with lids", "Marker"],
    },
    "water-source-emergency-plan": {
        "title": "Make a household water plan card",
        "steps": [
            "Write the number of people in your home and a three-day water total using one gallon per person per day.",
            "List two safe water sources and your local health department number.",
            "Add a date to check and rotate stored water.",
        ],
        "tools": ["Notebook", "Pen", "Clean water container", "Marker"],
    },
    "toolcraft-choosing-tools": {
        "title": "Match three wrenches to three bolts",
        "steps": [
            "Pick three bolts of different sizes and three wrenches from your kit.",
            "Test each fit by hand and note which wrench grips snugly.",
            "Inspect each wrench for cracks or burrs and set aside damaged ones.",
        ],
        "tools": ["Three bolts", "Wrenches", "Notebook"],
    },
    "toolcraft-sharpening-edges": {
        "title": "Practice sharpening on one dull garden tool",
        "steps": [
            "Clean the tool and secure it on a stable surface.",
            "Make slow strokes with a whetstone at the edge angle for two minutes.",
            "Test the edge on scrap paper and store the tool with the edge covered.",
        ],
        "tools": ["Dull hoe or trowel", "Whetstone", "Scrap paper", "Eye protection"],
    },
    "toolcraft-workshop-storage": {
        "title": "Map your dry tool wall",
        "steps": [
            "List your five most-used hand tools and mark a dry spot on a wall or shelf.",
            "Draw where each tool will hang with the edge protected.",
            "Add a label for each tool and check that the rack is fixed securely.",
        ],
        "tools": ["Paper", "Marker", "Dry wall or shelf", "Rack or hooks"],
    },
    "animal-care-water-feed": {
        "title": "Write a daily animal care card",
        "steps": [
            "Write clean water, food type, amount and timing for one animal.",
            "Add a note to wash hands and never give human medicine.",
            "Write the name and number of the owner or veterinarian.",
        ],
        "tools": ["Notebook", "Pen", "Water bowl or bucket"],
    },
    "animal-care-health-observation": {
        "title": "Start a five-minute animal observation log",
        "steps": [
            "Watch one animal for eating, drinking, breathing and movement.",
            "Write one line about what looks normal and one thing to keep watching.",
            "Add a veterinarian number and a note to keep sick animals apart.",
        ],
        "tools": ["Notebook", "Pen", "Water container"],
    },
    "animal-care-disaster-plan": {
        "title": "Pack a small animal grab bag",
        "steps": [
            "Write each animal's name, food and health record note on one sheet.",
            "Pack a carrier or leash, water, food and a copy of the record sheet in one bag.",
            "Write one backup place for animals and do a calm two-minute leash or carrier drill.",
        ],
        "tools": ["Carrier or leash", "Notebook", "Water bottle", "Tote bag"],
    },
    "scavenging-tool-and-fastener-rescue": {
        "title": "Sort one jar of salvaged fasteners",
        "steps": [
            "Spread the fasteners on a tray and check each for bent heads or chewed threads.",
            "Brush or wipe sound pieces dry and set damaged ones aside.",
            "Sort sound pieces by size and thread into labeled jars.",
        ],
        "tools": ["Tray", "Gloves", "Dry cloth", "Small jars", "Marker"],
    },
    "scavenging-upcycling-project": {
        "title": "Build a tested salvaged-material shelf",
        "steps": [
            "Pick two dry, sound boards and one sturdy bracket with no cracks.",
            "Measure, mark and plan one straight cut with eye protection on.",
            "Join with matched screws and test the shelf gently with a light load.",
        ],
        "tools": ["Salvaged boards", "Matched screws", "Screwdriver", "Eye protection", "Tape measure"],
    },
    "electrical-low-voltage-circuits": {
        "title": "Build a fused battery LED lamp on paper",
        "steps": [
            "Draw a battery, a fuse in series and one LED, and label each part.",
            "Check that the battery voltage matches the LED rating from its label.",
            "Test the circuit on a dry bench with a multimeter and check for heat.",
        ],
        "tools": ["Battery holder and cells", "LED and resistor kit", "Fuse holder", "Multimeter"],
    },
    "electrical-troubleshooting-low-voltage": {
        "title": "Trace one low-voltage lamp fault",
        "steps": [
            "Disconnect the battery and look for loose wires, heat marks or a burnt smell.",
            "Check the fuse and test one path for continuity with the multimeter.",
            "Fix the likely fault, replace the fuse with the same rating and retest.",
        ],
        "tools": ["Battery lamp", "Multimeter", "Spare fuse", "Notebook"],
    },
}


EXTRA_GLOSSARY = [
    {"term": "whetstone", "definition": "An abrasive stone used to sharpen a blade or tool edge with steady strokes."},
    {"term": "bevel", "definition": "The angled surface that slopes down to a cutting edge."},
    {"term": "series circuit", "definition": "A circuit with one path, so the same current passes through every part in order."},
    {"term": "parallel circuit", "definition": "A circuit with separate branches, so each branch has its own path to the power source."},
    {"term": "continuity", "definition": "A complete, unbroken path that lets current flow; a meter checks it on a disconnected circuit."},
]


EXTRA_TOPIC_GLOSSARY = {
    "water-boiling-disinfection": ["contamination", "disinfection", "filtration"],
    "water-filtration-storage": ["filtration", "contamination", "sanitation"],
    "water-source-emergency-plan": ["clean water", "contamination", "disinfection"],
    "toolcraft-choosing-tools": ["torque", "guarding", "personal protective equipment (PPE)"],
    "toolcraft-sharpening-edges": ["whetstone", "bevel", "personal protective equipment (PPE)"],
    "toolcraft-workshop-storage": ["rust", "lubricant", "personal protective equipment (PPE)"],
    "animal-care-water-feed": ["clean water", "biosecurity", "contamination"],
    "animal-care-health-observation": ["biosecurity", "contamination", "clean water"],
    "animal-care-disaster-plan": ["biosecurity", "clean water", "emergency plan"],
    "scavenging-tool-and-fastener-rescue": ["salvage", "torque", "thread"],
    "scavenging-upcycling-project": ["salvage", "sorting", "personal protective equipment (PPE)"],
    "electrical-low-voltage-circuits": ["low-voltage", "series circuit", "parallel circuit", "fuse"],
    "electrical-troubleshooting-low-voltage": ["multimeter", "continuity", "short circuit", "fuse"],
}
