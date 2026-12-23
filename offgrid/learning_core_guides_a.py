"""Study guide source data for coding and water topics.

Each entry is a tuple: overview paragraphs, key terms, recall pairs, scenario
(prompt, answer, explanation), common mistakes and a summary checklist.  The
builder in ``learning_core_study`` adds objectives, the drill, safety lines,
provenance and the level from the topic record.
"""

from __future__ import annotations

from typing import Any, Dict

GUIDES: Dict[str, Any] = {}

GUIDES["coding-first-steps"] = (
    [
        "Every small program has three parts: input, action and output. Input is the information the program reads, action is the one small step it does, and output is what it shows or saves for you.",
        "Small pieces are easy to test and easy to fix. Write a tiny version first, run it with one real example, and keep the code in its own folder so a mistake cannot touch other files.",
    ],
    [
        ("input", "The information a program reads before it does any work."),
        ("output", "The result a program shows on screen or saves to a file."),
        ("script", "A short file of commands that runs one small task."),
    ],
    [
        ("Which part of a program reads the chore name?", "The input part reads the chore name before the action runs."),
        ("In what order does a simple program work?", "Read one input, do one small action, then show or save the output."),
        ("Why test one small piece before adding more features?", "A small test shows what works and makes a fault easy to find."),
        ("Which folder should hold a practice script?", "A scratch folder with copies, so a mistake cannot touch important files."),
    ],
    (
        "You want to write a script that reads a chore and prints a reminder. What is the safest first version?",
        "Write a three-line script that reads the chore, makes one reminder line and prints it, then run it once with a real chore name.",
        "The tiny version covers input, action and output. You can test it and fix it before it grows.",
    ),
    [
        "Writing every feature before running the program once.",
        "Running a new script in a folder that holds important files.",
        "Ignoring the error text and guessing what went wrong.",
    ],
    [
        "Name the input, action and output on paper first.",
        "Work in a scratch folder with copies.",
        "Run the small script with one example.",
        "Read each error and write what happened.",
        "Stop before code touches other people's files, accounts or systems.",
    ],
)

GUIDES["coding-debugging"] = (
    [
        "A bug is a difference between what the code should do and what it does. Start by reading the exact error text and reproducing the fault with the same input, so you know the problem is real and repeatable.",
        "Change one small thing at a time and write down the result. A printed or logged value shows what the program really sees. If the last change made things worse, return to your known-good copy.",
    ],
    [
        ("bug", "A fault where a program does something different from what it should do."),
        ("reproduce", "Run the program again with the same input until the same fault appears."),
        ("known-good copy", "A saved copy of a version that worked, kept so you can return to it."),
        ("log", "A short printed record of a value or step that helps you see what the program did."),
    ],
    [
        ("What is the first step when a small script crashes with an error message?", "Read the error message and reproduce the fault with the same input."),
        ("Which three facts make the best debugging note?", "The input, the exact error text and the one change you tried."),
        ("Why keep a known-good copy before editing a script?", "It gives you a safe version to return to if the change makes things worse."),
        ("What does a print or log line show while you debug?", "It shows the value of a variable before it is used, so you can see where it goes wrong."),
    ],
    (
        "Your reminder script shows the wrong chore name. What do you try first?",
        "Run it again with the same chore name, copy the exact error or output, then print the value just before it is used.",
        "Evidence shows where the value changes. Guessing at several lines at once hides the real cause.",
    ),
    [
        "Changing many lines at once and hoping one of them fixes the bug.",
        "Deleting the known-good copy before the new version is tested.",
        "Skipping the error text and asking for help with no details.",
    ],
    [
        "Write the exact input and the exact error text.",
        "Save a known-good copy before editing.",
        "Change one line and test it once.",
        "Print or log the value that looks wrong.",
        "Stop and ask for help when a fix touches data you cannot restore.",
    ],
)

GUIDES["coding-functions-tests"] = (
    [
        "A function groups repeated steps under one clear name. Good functions do one job, take clear inputs and return a result. That makes them easy to read, reuse and test.",
        "Tests compare the result with what you expect. Test a normal input and at least one edge case, such as zero, empty text or a very large number. One passing example does not prove the function works for every input.",
    ],
    [
        ("function", "A named block of code that does one job and returns a result."),
        ("return value", "The result a function sends back to the code that called it."),
        ("edge case", "An unusual input at the limit of normal use, such as zero, empty text or a very large number."),
        ("test", "A small check that compares a program result with the expected answer."),
    ],
    [
        ("What makes a good function easy to reuse?", "One clear job, clear inputs and a returned result."),
        ("Which inputs should a quick test set include?", "At least one normal input and one edge-case input."),
        ("Why does one passing test not prove a function is correct?", "One example checks one input only. Other inputs, such as zero or empty text, can still fail."),
        ("What do you do after writing a function for a repeated job?", "Run checks for a normal input and an edge input, and compare the answer with a hand-worked result."),
    ],
    (
        "You write a function called double that should double a number. Which tests should you run?",
        "Check double(3) equals 6, then check an edge case such as double(0) or a negative number.",
        "A normal input and an edge input catch different mistakes. Compare each result with a value you worked out by hand.",
    ),
    [
        "Testing only the easiest example and assuming every input works.",
        "Giving one function several unrelated jobs.",
        "Using real customer data when dummy test data is enough.",
    ],
    [
        "Choose one repeated job and give the function a clear name.",
        "Write the smallest function that returns a result.",
        "Check one normal input and one edge input.",
        "Compare each result with a hand-worked answer.",
        "Get review before untested code touches important data or real accounts.",
    ],
)

GUIDES["coding-version-control"] = (
    [
        "Version control keeps a known-good copy of your work and records each change. A commit saves a snapshot with a short message. A diff shows exactly which lines changed between two versions, so you can review a change before you trust it.",
        "A branch lets you try an experiment without changing your main working copy. Make one focused change, review the diff, test it, then commit. The same habit works with plain backup folders when you do not use a version control tool yet.",
    ],
    [
        ("commit", "A saved snapshot of a project with a short message that says why it changed."),
        ("diff", "A view of the lines that changed between two versions of a file."),
        ("branch", "A separate line of work that lets you test a change without touching the main copy."),
        ("repository", "A folder that stores a project and its saved history."),
    ],
    [
        ("Before editing a working script, what is the safest first move?", "Save a known-good copy or make a commit first."),
        ("What does a diff show you before you commit?", "Exactly which lines changed between the old and new version."),
        ("What does a branch let you try safely?", "An experiment or new idea while the main working copy stays unchanged."),
        ("How often should you make a commit while a project works?", "After each small working change, with a short message that says why."),
    ],
    (
        "You want to try a new sorting feature in your script, but the current version works. What do you do?",
        "Commit the working version, make a branch for the experiment, change one thing, review the diff and test it before you merge.",
        "The working version stays safe, and the diff plus tests show whether the experiment is ready.",
    ),
    [
        "Editing files with no saved copy or commit first.",
        "Changing many things before reviewing the diff.",
        "Rewriting shared history or deleting branches without the owner's permission.",
    ],
    [
        "Save a known-good copy or commit before you edit.",
        "Make one focused change at a time.",
        "Review the diff before you commit.",
        "Commit each small working change with a clear message.",
        "Ask the repository owner before rewriting shared history or deleting branches.",
    ],
)

GUIDES["coding-local-automation"] = (
    [
        "A local automation is a small script that repeats an offline chore for you. It still follows the same pattern: clear input, small functions that do one action each, and a visible output. Write the chore in one sentence before you write any code.",
        "Automation can change many files in one run, so protect the data first. Test on dummy files, add a dry-run list that shows what would happen, keep a backup and ask for a confirmation before a destructive step. Keep the script inside its own folder.",
    ],
    [
        ("automation", "A script that repeats a chore without hand work, such as renaming a folder of files."),
        ("dry run", "A test run that lists or shows what a script would do without changing any files."),
        ("dummy files", "Throwaway copies used only for practice and tests."),
        ("backup", "A separate copy of files that you can restore if a run goes wrong."),
    ],
    [
        ("What is the safest way to start an automation that renames files?", "Test the rename logic on a small copy of dummy files first."),
        ("Why add a dry-run step to an automation?", "A dry run lists what the script would change before any real file is touched."),
        ("What should an automation keep before it changes important files?", "A backup copy and a clear confirmation step before the change."),
        ("What belongs in a short usage note for your script?", "What the script does, the folder it expects and how to stop or undo a run."),
    ],
    (
        "Your script is ready to rename every file in the folder. What is the safest first run?",
        "Run it in dry-run mode on a folder of dummy files, check the list, keep a backup and then run it once on the real folder.",
        "The dry run and dummy test show the exact result without risk. A backup protects the real files if something is wrong.",
    ),
    [
        "Running a new script on important files before testing on copies.",
        "Writing a script that deletes or moves files with no confirmation step.",
        "Letting the script write outside its own folder.",
    ],
    [
        "Write the chore as input, action and output in one sentence.",
        "Use small functions and test them on dummy files.",
        "Add a dry-run list and a confirmation step.",
        "Keep a backup and review the result before a real run.",
        "Stop and get the file owner's help before any destructive action.",
    ],
)

GUIDES["water-purification"] = (
    [
        "Treat all water from an unknown source as unsafe until you purify it. The main choices are boiling, filtering and chemical disinfection. Boiling kills most germs when it is done correctly and for the full time that local public-health guidance gives.",
        "A filter does not remove or kill every virus and chemical. Keep clean and dirty containers apart, wash your hands before handling treated water, and store it in a clean, covered container with a clear label.",
    ],
    [
        ("purification", "Making water safe to drink by killing or removing germs."),
        ("rolling boil", "A full boil with large bubbles rising so the water cannot be stirred down."),
        ("disinfection", "Treating water with an approved chemical or other method to kill germs."),
        ("cross-contamination", "Moving germs from dirty hands or containers into clean treated water."),
    ],
    [
        ("What is the safe assumption about water from an unknown source?", "Treat it as unsafe until it is properly purified."),
        ("Which method kills most germs by heat when done correctly?", "Bringing water to a rolling boil for the time local public-health guidance recommends."),
        ("Does a filter remove every virus and chemical contaminant?", "No. Many filters leave viruses or chemicals, so check the label and add another method when needed."),
        ("Why label treated water and keep it covered?", "The label marks it as treated, and the cover keeps dirt and germs out."),
    ],
    (
        "You find a clear bottle of water from an unknown source on a hike. What do you do?",
        "Treat it as unsafe: use local health guidance to boil it or disinfect it, or use a safe known source instead.",
        "Clear water can still carry germs. Proper treatment and clean storage make it safe to drink.",
    ),
    [
        "Drinking from an unknown source because the water looks clear.",
        "Using the same container for dirty and treated water.",
        "Guessing a boil time or dose instead of checking local guidance.",
    ],
    [
        "Treat unknown water as unsafe.",
        "Keep clean and dirty containers apart.",
        "Use a proven method for the full time local guidance gives.",
        "Store treated water covered and label it.",
        "Call the local health department for chemical contamination or illness.",
    ],
)

GUIDES["water-boiling-disinfection"] = (
    [
        "Boiling is a simple way to kill germs in clear water. Follow local public-health guidance for the time, such as a full rolling boil for one minute at normal elevation. Filter or settle cloudy water first so the heat works on clear water.",
        "Boiling and disinfection do not remove fuel, harmful chemicals or heavy metals. If the water smells unusual, looks oily or colored, or comes from a suspect source, do not treat it as drinking water. Find another source and call your local health department.",
    ],
    [
        ("full rolling boil", "A boil that cannot be stirred down, with large bubbles rising through the water."),
        ("disinfectant", "A germ-killing product used only as the label or local health guidance directs for drinking water."),
        ("settle", "Let suspended dirt sink to the bottom before you pour off clearer water."),
    ],
    [
        ("How long does CDC guidance say to boil clear water at normal elevation?", "One minute at a full rolling boil. Check local guidance for higher elevations."),
        ("Does boiling water that contains fuel or chemicals make it safe to drink?", "No. Boiling kills germs but leaves chemicals in the water."),
        ("What is the safe order for treating unknown water by boiling?", "Filter or settle cloudy water, bring it to a full rolling boil, then cool and store it in a clean covered container."),
        ("What do you do if you have no stove and clear water from an unknown source?", "Follow your health department's disinfection directions exactly, using only a disinfectant approved for drinking water."),
    ],
    (
        "A boil-water notice is active, and the tap water is cloudy and smells faintly of fuel. What do you do?",
        "Do not use the water for drinking. Use stored or bottled safe water and call your local health department about the smell before you use any tap water.",
        "Boiling kills germs but cannot remove fuel or chemicals. Smell and cloudiness are reasons to stop and get advice.",
    ),
    [
        "Boiling water that smells of fuel or chemicals and calling it safe.",
        "Guessing a boiling time or dose from memory instead of using current guidance.",
        "Cooling treated water in an open dirty container.",
    ],
    [
        "Settle or filter cloudy water first.",
        "Use the rolling boil time from local guidance.",
        "Use an approved disinfectant exactly as directed when there is no stove.",
        "Cool and store treated water in a clean covered container.",
        "Call the health department for unusual smell, color or chemical contamination.",
    ],
)

GUIDES["water-filtration-storage"] = (
    [
        "A filter removes some germs or dirt, but only the ones its label claims to remove. Read the label and instructions before you rely on it. Most portable filters do not remove viruses or chemicals, so plan a second step when those are possible.",
        "Store clean water in clean, covered, labeled containers and keep them away from dirty containers. A jar left open or in the sun can pick up germs again. Label the date and replace stored water on a set schedule.",
    ],
    [
        ("filter label", "The maker's list of what the filter removes, its rated life and any limits."),
        ("pretreatment", "Clearing cloudy water or adding another treatment step before a filter."),
        ("sanitized container", "A container cleaned and dried so it will not put germs into treated water."),
    ],
    [
        ("What claim should you check on a filter before a trip?", "That it is labeled to remove the germs or contaminants you are worried about."),
        ("Does storing treated water in a covered container help keep it safe?", "Yes. A clean, tight cover stops dirt, pests and new germs from getting in."),
        ("What is the safe order for filtering and storing water?", "Read the filter label and instructions, filter clear water and follow extra treatment guidance, then store it in a clean covered labeled container."),
        ("What do you do with a covered jar of treated water left open in the sun all day?", "Treat it as unsafe and use a clean, covered container for water you plan to drink."),
    ],
    (
        "You filter stream water with a small portable filter, then leave the bottle open on a sunny rock for a day. Can you drink it?",
        "Treat it as unsafe. Use clean, covered storage for drinking water and keep dirty containers away from it.",
        "The filter label may not cover viruses or chemicals, and an open bottle can pick up new germs. Covered storage protects what you treated.",
    ),
    [
        "Assuming a small filter removes every germ and chemical.",
        "Using a cracked filter or one past its rated life.",
        "Storing treated water in an open or dirty container.",
    ],
    [
        "Read the filter label and note what it removes.",
        "Pre-filter cloudy water and follow the maker's instructions.",
        "Add another treatment when viruses or chemicals are possible.",
        "Wash and dry covered jars and label them with a date.",
        "Treat open or dirty stored water as unsafe.",
    ],
)

GUIDES["water-source-emergency-plan"] = (
    [
        "A household water plan lists a safe stored supply, a backup source and a treatment method. Ready.gov advises at least one gallon per person per day for several days for drinking and sanitation. Write the total for your household and a schedule to check and rotate stored water.",
        "Some water cannot be made safe by treatment. Water with fuel, toxic chemicals or radioactive material is a stop line: do not drink or use it. Use bottled water and call your local health department when tap water may be unsafe.",
    ],
    [
        ("stored supply", "Safe water kept in clean covered containers for an emergency."),
        ("rotation schedule", "Dates set to check and replace stored water before it gets old."),
        ("backup source", "A second safe water source you can use if the first one fails."),
    ],
    [
        ("What daily water amount should a household plan allow per person for several days?", "At least one gallon per person per day for several days."),
        ("Can boiling make water contaminated with fuel or toxic chemicals safe?", "No. Boiling does not remove fuel or toxic chemicals. Find another safe source."),
        ("In what order do you build a household water plan?", "List safe water sources and local health contacts, set a daily amount per person and write a rotation schedule, then store and label clean water and check it against the schedule."),
        ("What do you do when tap water smells of fuel after a flood?", "Do not drink or use it. Use bottled water and call your local health department or emergency services."),
    ],
    (
        "A flood has just ended and the tap water smells of fuel. Your neighbor plans to boil it for drinking. What do you say?",
        "Boiling will not remove fuel. Do not drink or use the tap water. Use bottled water and call the local health department for advice.",
        "Fuel and toxic chemicals stay in the water after boiling. The safe path is another source and official advice.",
    ),
    [
        "Boiling water with fuel or chemical contamination to make it safe.",
        "Storing untreated water with no label or rotation date.",
        "Ignoring a health department notice about tap water.",
    ],
    [
        "List safe water sources and local health contacts.",
        "Store at least one gallon per person per day for several days.",
        "Write a rotation schedule and label containers.",
        "Keep a backup source and treatment method.",
        "Use bottled water from a safe source when water may contain fuel or toxic chemicals, and call the health department.",
    ],
)

GUIDES["survival-shelter"] = (
    [
        "Shelter protects your body heat from wind, rain and cold ground. Pick a high, level spot away from dead limbs and flood channels. Block wind and rain, then insulate from the ground, because cold ground pulls body heat away even indoors.",
        "Keep some air moving inside a shelter and never burn a fuel stove or heater in a closed tent or room. A small vent or open flap helps, and any combustion stove stays outside. Unstable buildings and flood channels are stop lines.",
    ],
    [
        ("shelter", "A dry place that blocks wind, rain, cold or heat and has some fresh air."),
        ("ground insulation", "Layers such as a mat, leaves or boards that stop body heat from draining into the ground."),
        ("flood channel", "A low gully or creek bed where water gathers and can rise fast."),
        ("carbon monoxide", "An invisible, odorless gas from fuel stoves and heaters that can kill in a closed space."),
    ],
    [
        ("Which spot is safest when you need shelter quickly?", "High, level ground away from dead trees and dry flood channels."),
        ("Why is insulation from the ground important for warmth?", "The ground pulls body heat away quickly, even when you are indoors."),
        ("Is a small fuel stove safe inside a fully closed tent or shelter?", "No. Never burn fuel in a closed shelter because of carbon monoxide and fire risk."),
        ("In what order do you set up an emergency shelter?", "Choose a safe high level spot, block wind and rain, then insulate from the ground and keep some ventilation."),
    ],
    (
        "Cold rain starts and you find a flat spot beside a dry creek bed and a patch of dead trees. Do you stop there?",
        "No. Move to high, level ground away from the dead trees and flood channel, then set up wind and ground insulation with some air flow.",
        "Creek beds can flood fast and dead limbs can fall. A safe spot matters more than the first flat patch.",
    ),
    [
        "Choosing low ground near a creek for quick shelter.",
        "Lying directly on cold ground without insulation.",
        "Closing every vent around a fuel stove or heater.",
    ],
    [
        "Choose high, level ground clear of dead limbs and flood channels.",
        "Block wind and rain on the outside.",
        "Insulate from the ground with mats, leaves or boards.",
        "Keep a vent or opening for fresh air.",
        "Keep all fuel stoves and heaters outside closed shelters.",
    ],
)

GUIDES["shelter-heating-carbon-monoxide"] = (
    [
        "Carbon monoxide is an invisible, odorless gas that can kill in a closed space. It comes from fuel-burning heaters, generators, grills, stoves and blocked chimneys. Never run a generator, charcoal grill or fuel heater in a home, garage, basement, tent or other enclosed space.",
        "Install carbon monoxide alarms, test them and keep vents and flues clear. If an alarm sounds or someone has headache, dizziness, nausea or confusion, move everyone to fresh air, call emergency services and wait for responders before re-entering.",
    ],
    [
        ("carbon monoxide", "An invisible, odorless gas from burning fuel that can kill in a closed space."),
        ("CO alarm", "A device that sounds when carbon monoxide reaches a dangerous level."),
        ("flue", "The pipe or channel that carries exhaust gas out of a heating appliance."),
        ("backdraft", "Exhaust gas that flows back into a room instead of up and out the flue."),
    ],
    [
        ("Can a fuel generator run in a garage to heat a room during a power cut?", "No. Run generators outdoors only, away from doors, windows and vents."),
        ("What is carbon monoxide?", "An invisible, odorless gas that can kill in a closed space."),
        ("After a carbon monoxide alarm sounds and stops, is it safe to open a window and go back to sleep?", "No. Move everyone to fresh air, call emergency services and do not re-enter until responders say it is safe."),
        ("In what order do you respond to a carbon monoxide alarm?", "Move everyone to fresh air, call emergency services from outside, then wait for responders before re-entering."),
    ],
    (
        "The power is out. A family member wheels a fuel generator into the garage to run a heater. What do you do?",
        "Stop them at once. Keep the generator outdoors, far from doors, windows and vents, and use safe blankets or another safe heat source indoors.",
        "Generator exhaust can fill a garage and home with carbon monoxide. Outdoors only is the clear rule.",
    ),
    [
        "Running a generator or charcoal grill in a garage, basement or tent.",
        "Ignoring a carbon monoxide alarm after it stops.",
        "Blocking a heating appliance vent or flue.",
    ],
    [
        "Keep generators, grills and fuel heaters outdoors only.",
        "Install, test and know the sound of CO alarms.",
        "Keep vents, chimneys and flues clear.",
        "If an alarm sounds, move everyone to fresh air.",
        "Call emergency services from outside and wait for the all-clear before re-entering.",
    ],
)

GUIDES["shelter-indoor-emergency"] = (
    [
        "During a community emergency, follow local officials and emergency services for shelter-in-place or evacuation orders. Shelter in place means staying inside a safe building and closing it up only when officials say to. Keep a battery or hand-crank radio for updates.",
        "If you must leave, take your kit, use the official safe route and check in with your household at the meeting place. Never walk or drive into flood water or smoke. If there is smoke, gas, a carbon monoxide alarm or rising water, leave by a safe route and call for help.",
    ],
    [
        ("shelter in place", "Staying inside a safe building and closing it up as officials direct during an emergency."),
        ("evacuation route", "The official safe road or path to leave an area during an emergency."),
        ("safe room", "A room you can close up when officials tell you to shelter in place, with few windows and a way to get fresh air if needed."),
    ],
    [
        ("Who should you follow for shelter-in-place or evacuation orders?", "Local officials and emergency services."),
        ("What does shelter in place mean?", "Stay inside a safe building and close it up when officials say to."),
        ("In what order do you evacuate a home?", "Check the official instruction and route, take your kit and leave by the safe route, then check in with your household at the meeting place."),
        ("Officials order evacuation, but the shortest road is under flood water. What do you do?", "Take the official safe route and never drive or walk into flood water."),
    ],
    (
        "Officials order evacuation for your street, and the fastest road is low and flooded. What do you do?",
        "Use the official safe route from your plan, take your kit and check in at the meeting place. Never drive into the flood water.",
        "Flood water can hide a washed-out road. The official route is chosen to be passable and safe.",
    ),
    [
        "Guessing about whether to stay or leave during an active warning.",
        "Leaving without the kit or meeting plan.",
        "Driving or walking into flood water or smoke.",
    ],
    [
        "Follow local officials for shelter or evacuation orders.",
        "Keep a battery or hand-crank radio for updates.",
        "Know how to close one safe room if ordered.",
        "Take your kit and use the official safe route if you leave.",
        "Take a safe route away from flood water and smoke; call for help when someone is in danger.",
    ],
)

GUIDES["shelter-weatherproofing"] = (
    [
        "Low-cost weatherproofing stops drafts and keeps heat inside without roof work. Find where cold air enters, then use simple, reversible fixes such as a draft strip on a door that still closes. Keep vents and heating appliance air intakes clear.",
        "Never block a flue or ventilation opening to keep heat in. Fresh air removes moisture and fumes, and a sealed home can trap carbon monoxide or grow mold. Stop and call a qualified person for gas backdraft, blocked vents, large mold or any roof, gas, electrical or structural work.",
    ],
    [
        ("draft strip", "A removable seal or brush that closes the gap around a door or window to stop cold air."),
        ("ventilation opening", "An air vent or intake that must stay clear so fresh air can enter."),
        ("backdraft", "Exhaust or fumes flowing back into a room instead of leaving through a flue."),
        ("reversible fix", "A change you can remove without damage, such as window film or a removable strip."),
    ],
    [
        ("Which low-cost weatherproofing step is safe and reversible?", "Adding a draft strip to a door that still closes and keeps vents clear."),
        ("Is it safe to block a heating appliance vent or flue with insulation?", "No. Vents and flues must stay clear so fresh air enters and fumes leave."),
        ("In what order do you weatherproof one room?", "Find where cold air enters, apply a reversible draft fix, then check the room stays dry and vents stay clear."),
        ("A room feels cold and someone suggests sealing the only air vent. What is the safe response?", "Keep the vent clear and move or insulate near it instead. Fresh air removes moisture and fumes."),
    ],
    (
        "A bedroom has one small air vent and feels cold at night. Someone wants to cover the vent with a towel. What do you do?",
        "Leave the vent open and fix the draft around the window or under the door with a removable strip instead.",
        "Blocking the only vent can trap moisture and carbon monoxide. Draft fixes cut the cold without closing fresh air.",
    ),
    [
        "Blocking vents, flues or air intakes to keep heat in.",
        "Climbing on a roof or ladder to make repairs.",
        "Air-sealing over damp patches or mold.",
    ],
    [
        "Find drafts and moisture sources first.",
        "Use removable strips or film that keep the door closing and vents open.",
        "Keep vents and flues clear.",
        "Check the room for dryness and working ventilation afterward.",
        "Call a qualified person for roof, gas, electrical, large mold or structural work.",
    ],
)

GUIDES["fire-safety"] = (
    [
        "Fire safety starts before any flame. Check local burn rules and bans, wind and overhead clearance. Keep fuel, tents, paper and dry grass far away, and have water or an extinguisher ready before you light anything.",
        "Never leave a fire unattended. Stay with it until it is completely out and cold, and keep a clear way to escape. If a fire grows beyond a small controlled flame, call the fire department and get everyone to safety.",
    ],
    [
        ("burn ban", "A local rule that limits or forbids outdoor fires because of dry or windy conditions."),
        ("clearance", "The open space around a fire that is free of burnable material and overhead branches."),
        ("extinguisher", "A tested device for small fires only, used when you know how and have a clear exit."),
        ("unattended", "Any fire with no person watching it."),
    ],
    [
        ("What must be true before you light a small warming fire?", "Clear ground and overhead space, no burn ban, water or an extinguisher ready and someone watching."),
        ("Which items belong far away from any flame?", "Fuel canisters, tents, paper and dry grass."),
        ("Is it safe to leave a small fire burning while you sleep if it is in a stone ring?", "No. Never leave a fire unattended."),
        ("In what order do you prepare and finish a small fire?", "Check rules, wind and clearance, prepare water or an extinguisher, then light briefly and stay with it until it is fully out."),
    ],
    (
        "You want to light a small fire for warmth, but the grass is dry and the wind is rising. What do you do?",
        "Do not light it. A burn ban or dry, windy conditions make a small fire spread fast. Use layers or a safe shelter instead.",
        "Dry fuel and wind can turn a tiny flame into a wildfire. Fire safety starts with deciding not to light.",
    ),
    [
        "Lighting a fire during a burn ban or in windy, dry grass.",
        "Leaving a fire smoldering when you walk away or sleep.",
        "Using fuel or lighter fluid on an already lit fire.",
    ],
    [
        "Check local burn rules, wind and clearance first.",
        "Keep fuel, tents and dry grass far from the flame.",
        "Have water or an extinguisher ready.",
        "Watch the fire until it is completely out and cold.",
        "Call the fire department if a fire grows beyond a small controlled flame.",
    ],
)

GUIDES["fire-cooking-safety"] = (
    [
        "Cooking heat needs a clear, level spot and a person watching. Keep cloth, paper and fuel away from the burner and turn pot handles toward the back so they cannot be bumped. Use camp stoves and grills outdoors only, away from doors, windows and tents.",
        "Never leave cooking unattended. For a small pan fire, turn off the heat if safe, cover the pan with a lid if you can do so safely, and call the fire department if it does not go out at once. If a fire grows or spreads, get out, stay out and call for help.",
    ],
    [
        ("pan fire", "A small fire in a cooking pan, usually from overheated oil."),
        ("clearance zone", "The area around a stove kept free of cloth, paper, fuel and other burnable items."),
        ("carbon monoxide", "An invisible, odorless gas from fuel stoves that can kill in a tent or closed space."),
    ],
    [
        ("Which setup is safest for a camp stove?", "Outdoors, on a level spot, away from doors, windows and tents."),
        ("Why should pot handles be turned toward the back of the stove?", "So they cannot be bumped and tip hot food or water onto someone."),
        ("In what order do you cook with a fire or stove?", "Clear burnable items away from the stove, light and watch the cooking heat, then put the flame out and confirm it is cool."),
        ("What do you do if a pan of oil catches fire on the stove?", "Stay calm, turn off the heat if safe, cover the pan with a lid if you can do so safely, and call the fire department if it does not go out at once."),
    ],
    (
        "A pot of oil starts to smoke and then flames in the kitchen. What do you do?",
        "Turn off the heat if safe, cover the pan with a lid if you can do so safely, and call the fire department if it does not go out at once. If it grows, get out and stay out.",
        "Covering a small pan fire cuts off air. Water on hot oil makes it spread, so leave and call for help if it grows.",
    ),
    [
        "Leaving cooking heat unattended.",
        "Using a camp stove or grill inside a tent or closed space.",
        "Pouring water on a hot oil fire.",
    ],
    [
        "Keep burnable items away from the stove.",
        "Turn pot handles toward the back.",
        "Use fuel stoves and grills outdoors only.",
        "Stay with cooking heat until it is out and cool.",
        "Cover a small pan fire if safe; get out and call for help if it grows.",
    ],
)

GUIDES["fire-smoke-alarms-extinguishers"] = (
    [
        "Smoke alarms buy time to escape. Install them in every bedroom, outside each sleeping area and on every level. Test each alarm once a month with the test button and replace the whole alarm 10 years from the manufacture date.",
        "Hear the alarm and get everyone outside to the meeting place, then call the fire department from outside. Never go back inside for things. Use an extinguisher only on a small fire if you are trained and have a clear exit; otherwise leave at once.",
    ],
    [
        ("smoke alarm", "A device on the ceiling or wall that sounds when smoke reaches it."),
        ("manufacture date", "The date the alarm was made, printed on its back. Replace the alarm 10 years from this date."),
        ("extinguisher", "A tested device for small fires only, used when you are trained and have a clear exit."),
        ("meeting place", "The agreed outside spot where everyone gathers after leaving a building."),
    ],
    [
        ("How often should you test smoke alarms with the test button?", "At least once a month."),
        ("When should a smoke alarm be replaced?", "10 years from the date it was manufactured, not from the day it was installed."),
        ("In what order do you act when a smoke alarm sounds?", "Get everyone outside, stay outside at the meeting place, then call the fire department from outside."),
        ("What do you do about a small bin fire if you have never used an extinguisher?", "Get outside, stay outside and call the fire department."),
    ],
    (
        "A smoke alarm chirps once a minute and the alarm on the ceiling is 12 years old. What do you do?",
        "Replace the alarm now and check the others. A chirp often means a low battery, and an alarm older than 10 years should be replaced as a whole unit.",
        "Old or chirping alarms can fail in a real fire. Testing monthly and replacing at 10 years keeps them working.",
    ),
    [
        "Painting over a smoke alarm or removing its battery to stop a chirp.",
        "Going back inside a burning building for belongings.",
        "Fighting a fire bigger than a small pan without training or a clear exit.",
    ],
    [
        "Install smoke alarms in every bedroom, outside sleeping areas and on every level.",
        "Test them monthly with the test button.",
        "Replace each alarm 10 years from the manufacture date.",
        "Leave first, call the fire department from outside and never go back.",
        "Use an extinguisher only if trained, with a clear exit and a small fire.",
    ],
)

GUIDES["fire-wildfire-preparedness"] = (
    [
        "Wildfire readiness starts with the space around your home. Keep dry grass, leaves, firewood and propane cylinders away from walls and vents. Do not use tools that throw sparks on dry days, and follow local fire bans.",
        "Make an evacuation card with your kit location, route and two contacts. Leave early when officials warn, before smoke and embers make the roads dangerous. Never fight a wildfire yourself or climb on a roof.",
    ],
    [
        ("red flag warning", "An official alert that hot, dry and windy weather makes wildfire likely."),
        ("ember", "A small burning piece of wood or grass carried by wind that can start a new fire."),
        ("evacuation card", "A written note with your kit location, evacuation route and two contacts."),
        ("defensible space", "The area around a home kept clear of dry fuel to slow a wildfire."),
    ],
    [
        ("Which items should be moved away from walls and vents before fire season?", "Dry grass, leaves, firewood and propane cylinders."),
        ("Is it safe to wait until you see flames before leaving during a wildfire warning?", "No. Leave early when officials warn, before roads become dangerous."),
        ("In what order do you prepare for wildfire season?", "Clear dry fuel from near walls and vents, prepare your kit and evacuation route, then leave early when officials tell you."),
        ("What is the safer choice when a neighbor plans to stay and spray the roof with a garden hose?", "Leave early as officials advise and keep the route clear for firefighters."),
    ],
    (
        "A red flag warning is issued for your area and you see smoke on the horizon. What do you do?",
        "Check official evacuation orders, get your kit and leave early by your planned route if told or if you feel unsafe.",
        "Leaving early keeps the roads open for firefighters and avoids being trapped by fast smoke and embers.",
    ),
    [
        "Waiting to see flames before packing or leaving.",
        "Using spark-throwing tools on dry, windy days.",
        "Fighting a wildfire yourself or climbing on a roof.",
    ],
    [
        "Keep dry fuel away from walls and vents.",
        "Follow local fire bans and spark rules.",
        "Write an evacuation card with kit location, route and contacts.",
        "Leave early when officials warn or order evacuation.",
        "Leave early, call emergency services and leave firefighting and roof work to qualified people.",
    ],
)

GUIDES["first-aid-basics"] = (
    [
        "First aid starts with scene safety. Check for traffic, fire, live power or deep water before you step in. Call local emergency services early for serious injury, bleeding, breathing trouble or unresponsiveness, and follow the dispatcher's instructions.",
        "For serious bleeding, put on gloves or a barrier and press firmly on the wound with a clean cloth or dressing. Keep the person calm and warm while you wait for help. This is not medical diagnosis or training; take a certified class to go further.",
    ],
    [
        ("scene safety", "Checking that the place is safe for you and the injured person before you help."),
        ("direct pressure", "Pressing firmly on a bleeding wound with a clean cloth, dressing or barrier."),
        ("barrier", "Gloves or a clean layer that protects you and the person from blood contact."),
        ("dispatcher", "The trained person who answers your emergency call and gives instructions."),
    ],
    [
        ("You find someone bleeding on the arm. What comes first?", "Make sure the scene is safe, call emergency services and apply firm direct pressure with a barrier."),
        ("What is pressing firmly on a wound with a clean cloth or dressing called?", "Direct pressure."),
        ("If someone is not breathing normally, should you wait and see before calling for help?", "No. Call local emergency services at once."),
        ("In what order are the first aid first steps?", "Check the scene is safe, call local emergency services, then apply pressure and keep the person calm and warm."),
    ],
    (
        "You come across a person lying beside a road with a bleeding arm. What do you do first?",
        "Check for traffic and other danger, call emergency services, then put on gloves or a barrier and press firmly on the wound while you keep the person warm.",
        "Scene safety protects both of you. Early call and firm pressure help until responders arrive.",
    ),
    [
        "Rushing into a road or a live-wire scene without checking danger.",
        "Touching blood with bare hands when a barrier is available.",
        "Waiting to call emergency services for serious bleeding or breathing trouble.",
    ],
    [
        "Check the scene is safe before you help.",
        "Call local emergency services early and follow the dispatcher.",
        "Use gloves or a barrier and press firmly on serious bleeding.",
        "Keep the person calm and warm.",
        "Stop and call for help for any injury beyond your training.",
    ],
)

GUIDES["first-aid-bleeding-wounds"] = (
    [
        "Serious bleeding can become dangerous in minutes. Blood that spurts, soaks through a dressing or will not stop after firm pressure needs emergency help. A pale, confused or very sleepy person is also a reason to call at once.",
        "Call local emergency services, put on gloves or a clean barrier and press hard directly on the wound. Keep the person calm and warm and follow the dispatcher's instructions. This guide stays at recognition, calling for help and direct pressure, not advanced wound care.",
    ],
    [
        ("direct pressure", "Firm steady pressing on a bleeding wound with a clean cloth, dressing or barrier."),
        ("dressing", "A clean pad or cloth placed over a wound to help control bleeding."),
        ("barrier", "Gloves or a clean cover that lowers contact with blood."),
        ("deep wound", "A cut that reaches far into the skin or tissue and needs emergency care."),
    ],
    [
        ("A deep cut is bleeding heavily. What comes first?", "Check the scene is safe, call local emergency services and press firmly on the wound with a clean barrier."),
        ("Does a glove or clean barrier help when you press on a bleeding wound?", "Yes. It protects you and the person you are helping from blood contact."),
        ("In what order do you care for a bleeding wound?", "Check the scene is safe and call emergency services, press firmly with a clean barrier, then keep the person calm and warm and follow dispatcher instructions."),
        ("What is direct pressure in bleeding care?", "Pressing firmly on the wound with a clean cloth or dressing to slow the bleeding."),
    ],
    (
        "A friend cuts their hand deeply and the blood soaks through the first cloth. What do you do?",
        "Call emergency services, keep firm pressure on the wound with a fresh clean barrier on top of the first, and follow the dispatcher. Keep them calm and warm.",
        "Soaking through means the wound needs emergency care. Do not remove the first cloth; press on top and follow the dispatcher.",
    ),
    [
        "Washing a deep wound instead of calling emergency services.",
        "Pressing with bare hands when gloves or a clean barrier are available.",
        "Trying advanced techniques you have not been trained in.",
    ],
    [
        "Check scene safety and call emergency services for serious bleeding.",
        "Put on gloves or a clean barrier.",
        "Press firmly on the wound with a clean dressing.",
        "Keep the person calm and warm.",
        "Follow the dispatcher and call for help when unsure.",
    ],
)

GUIDES["first-aid-breathing-emergency"] = (
    [
        "A person who does not respond or is not breathing normally needs emergency help at once. Check the scene is safe, see if the person responds and look for normal breathing. Gasping or no normal breathing is an emergency, even if the person moves a little.",
        "Call local emergency services immediately, put the phone on speaker and follow the dispatcher's instructions. Stay with the person and tell the dispatcher what you see. This is not a substitute for certified first aid training; take a class to learn more.",
    ],
    [
        ("unresponsive", "A person who does not answer or react when you speak to them or touch their shoulder."),
        ("abnormal breathing", "Gasping, very slow or missing breathing, which is a sign of an emergency."),
        ("dispatcher", "The trained person who answers your emergency call and gives step-by-step instructions."),
        ("emergency services", "The local ambulance, fire or medical service you call for a life-threatening emergency."),
    ],
    [
        ("Someone is unresponsive and not breathing normally. What do you do?", "Call local emergency services immediately, put the phone on speaker and follow the dispatcher's instructions."),
        ("Are breathing trouble and unresponsiveness emergencies that need an immediate call for help?", "Yes. Call local emergency services right away."),
        ("In what order do you respond to an unresponsive person?", "Check the scene is safe and see if the person responds, call emergency services and follow the dispatcher, then stay with the person and tell the dispatcher what you see."),
        ("If someone does not respond and is not breathing normally, what number do you call at once?", "Local emergency services, and follow the dispatcher's instructions."),
    ],
    (
        "You find a person lying still who does not answer when you call and is not breathing normally. What is your first action?",
        "Check the scene is safe, call local emergency services at once, put the phone on speaker and follow the dispatcher while you stay with the person.",
        "Time without oxygen matters. The dispatcher can guide you through the right steps for your training level.",
    ),
    [
        "Waiting to see if a person who is not breathing normally feels better.",
        "Giving rescue steps you have not been trained in instead of calling for help.",
        "Leaving a person alone after calling emergency services.",
    ],
    [
        "Check scene safety and check for a response.",
        "Call local emergency services immediately for unresponsive or abnormal breathing.",
        "Put the phone on speaker and follow the dispatcher.",
        "Stay with the person and report what you see.",
        "Take a certified first aid class to go beyond this basic response.",
    ],
)

GUIDES["first-aid-kit-training-plan"] = (
    [
        "A basic household first aid kit holds adhesive bandages, clean dressings, gloves, a barrier and a card with local emergency numbers. Check it for missing, damaged or expired items on a set date. Keep it where everyone can find it and teach the household what is inside.",
        "A kit works best when someone knows how to use it and how to call for help. Plan a certified first aid and CPR class for the household. This is general preparation only, not medical advice; call local emergency services for a real emergency.",
    ],
    [
        ("first aid kit", "A stocked set of basic dressings, gloves and barriers for small injuries and emergencies."),
        ("expiry date", "The date after which a medical supply should not be used."),
        ("certified first aid class", "Training from a recognized provider that teaches first aid and CPR skills."),
        ("emergency numbers", "The phone numbers for local emergency services, kept where everyone in the household can find them."),
    ],
    [
        ("Which items belong in a basic household first aid kit?", "Adhesive bandages, clean dressings, gloves, a barrier and a card with emergency numbers."),
        ("Is taking a certified first aid class more useful than only owning a kit?", "Yes. A kit helps most when someone is trained to use it."),
        ("In what order do you prepare first aid readiness for a household?", "Check the kit for missing, damaged or expired items, write local emergency numbers on a card in the kit, then book a certified first aid and CPR class."),
        ("Where do local emergency numbers belong in a first aid kit?", "On a card inside the kit so anyone can call quickly."),
    ],
    (
        "Your household has a first aid kit, but nobody knows how to use a dressing or call emergency services calmly. What do you do?",
        "Check the kit on a set date, put emergency numbers on a card inside it and book a certified first aid and CPR class for the household.",
        "Supplies and training work together. Knowing what to do makes the kit useful in a real emergency.",
    ),
    [
        "Keeping a kit with expired or missing items.",
        "Owning a kit but never learning first aid or CPR.",
        "Storing the kit where no one can find it in a hurry.",
    ],
    [
        "Check the kit for missing, damaged or expired items.",
        "Add clean dressings, gloves and a barrier.",
        "Put local emergency numbers on a card inside the kit.",
        "Find and book a certified first aid and CPR class for the household.",
        "Call emergency services and follow the dispatcher in a real emergency.",
    ],
)
