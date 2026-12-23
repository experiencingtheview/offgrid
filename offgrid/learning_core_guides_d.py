"""Study guide source data for weather, security and planning topics."""

from __future__ import annotations

from typing import Any, Dict

GUIDES: Dict[str, Any] = {}

GUIDES["weather-reading"] = (
    [
        "Start with the official forecast, then look at the sky for clues. Clouds, a wind shift and a falling pressure trend can show that weather is changing. Use those signs to add a safety margin to your plan, not to replace the official warning.",
        "Set a turn-back time and choose a shelter option before you go. When thunder, lightning, flooding or a severe warning arrives, move to a safe place at once and call emergency services for danger to life.",
    ],
    [
        ("forecast", "The official prediction of weather from a weather service."),
        ("safety margin", "Extra time or resources you plan so a change in weather does not trap you."),
        ("pressure trend", "Whether barometric pressure is falling, steady or rising over time."),
        ("turn-back time", "A set time to stop and return, chosen before you start."),
    ],
    [
        ("Which is the best weather plan for a day outside?", "Check the official forecast, watch clouds and wind, and set a turn-back time with a safety margin."),
        ("In what order do you plan an outing around weather?", "Check the official forecast, watch clouds, wind and pressure trends, then set a turn-back time and a shelter option."),
        ("Should you plan for lightning and flash floods days in advance?", "Yes. These hazards are worth planning around well before the day of the trip."),
        ("What is a safety margin in a weather plan?", "Extra time and a shelter option in case storms, heat or cold arrive early."),
    ],
    (
        "The morning forecast looks clear, but dark clouds build and the wind turns cold after lunch. What do you do?",
        "Stop, check the latest official forecast and move to your planned shelter or turn back early instead of finishing the outing.",
        "Clouds and a wind shift are clues that weather is changing. The safety margin is there for exactly this moment.",
    ),
    [
        "Planning from the morning sky alone and skipping the official forecast.",
        "Leaving no spare time for a storm, heat or cold.",
        "Continuing outside after thunder or a severe weather warning.",
    ],
    [
        "Check the official forecast and warnings first.",
        "Watch clouds, wind shifts and pressure trends.",
        "Set a turn-back time with a safety margin.",
        "Choose a shelter option before you leave.",
        "Move to safety and call for help when severe weather arrives.",
    ],
)

GUIDES["weather-clouds-fronts"] = (
    [
        "A front is the boundary between two air masses, and it often brings a change in cloud, wind and rain. Cloud shapes and a sharp wind shift can show which air is arriving. A falling barometric pressure trend often comes with approaching bad weather.",
        "Use sky signs only beside the official forecast. Step outside in good time, note the clouds and wind, then check pressure if you have a barometer. A forecast warning still decides when you stay inside.",
    ],
    [
        ("front", "The boundary between two air masses, often linked to changing weather."),
        ("air mass", "A large body of air with similar temperature and moisture."),
        ("barometric pressure", "The weight of the air, measured by a barometer and shown as a trend over time."),
        ("wind shift", "A clear change in wind direction that can mark a front passing."),
    ],
    [
        ("What is a front in weather?", "The boundary between two air masses."),
        ("What does a falling barometric pressure trend often mean?", "Approaching bad weather is more likely."),
        ("Which should decide your safety plan when they disagree?", "The official forecast and warnings, not your own sky reading."),
        ("Which signs do you note when reading the sky?", "Cloud shapes, wind direction and changes, and the pressure trend."),
    ],
    (
        "You see tall, dark clouds and the wind shifts sharply, but your morning forecast said clear. What do you do?",
        "Check the latest official forecast for warnings and plan for a shelter or early return.",
        "Sky signs can show a change before the old forecast does. Use them to check the latest official information and act in time.",
    ),
    [
        "Treating sky signs as a replacement for official warnings.",
        "Reading pressure once and ignoring the trend.",
        "Staying outside to watch a fast storm arrive.",
    ],
    [
        "Check the official forecast first.",
        "Note cloud shapes and wind direction.",
        "Watch the pressure trend.",
        "Compare your notes with what actually happened.",
        "Follow official warnings over your own sky reading.",
    ],
)

GUIDES["security-digital-privacy"] = (
    [
        "Private data stays safer with simple defaults: strong unique passphrases, timely software updates, private file permissions and fewer open network services. A local-only app still needs these basics, because one lost or shared device can expose everything.",
        "Back up important data before any change. Then make one small fix at a time, such as closing an unused service or finishing an update. Get qualified help before you touch accounts, keys or networks you do not fully understand.",
    ],
    [
        ("passphrase", "A long private text used to unlock an account or device, stronger than a short password."),
        ("file permissions", "Settings that control who may read, change or run a file."),
        ("loopback-only", "A service that listens only on the same device and is not open to the network."),
        ("backup", "A separate copy of important data that you can restore after a change or loss."),
    ],
    [
        ("What is a safe default for a laptop with private notes?", "Loopback-only services, strong passphrases, updated software and backups."),
        ("In what order do you apply privacy fixes on a device?", "Back up private data, use strong keys and owner-only permissions, then update software and close unused ports."),
        ("Does a local-only app still need basic security?", "Yes. One lost or shared device can expose all of its data."),
        ("What should you make before changing a system?", "A backup that you know how to restore."),
    ],
    (
        "You want to try a new settings change on your laptop, but it holds private notes and family photos. What do you do first?",
        "Back up the private folder to a separate drive, check that you can open a restored file, then make one small settings change at a time.",
        "A tested backup turns a mistake into a small delay instead of lost data. Small steps show which change caused a problem.",
    ),
    [
        "Reusing one password across several accounts.",
        "Changing security settings with no backup.",
        "Opening a network service you do not understand.",
    ],
    [
        "Back up private data first and test a restore.",
        "Use strong passphrases and owner-only file permissions.",
        "Install software updates on time.",
        "Close unused network services and keep local ones local.",
        "Get qualified help before touching accounts, keys or unknown networks.",
    ],
)

GUIDES["planning-emergency"] = (
    [
        "A household emergency plan is a short written card that says who to call, where to meet and how to check in. It also lists water, food, medicine and power needs for a few days, so no one has to guess during a stressful moment.",
        "Share copies with everyone at home and keep one where you can reach it quickly. If phones fail, agree on a physical meeting place. Practice the plan together, then update the card when contacts, medicines or routes change.",
    ],
    [
        ("meeting point", "A physical place your household agrees to go to if phones or local lines fail."),
        ("check-in plan", "An agreed way and time for household members to confirm they are safe."),
        ("communication plan", "Written contacts, methods and rules for reaching each other in an emergency."),
    ],
    [
        ("Which item belongs most in a household emergency plan?", "A contact list, meeting points and a communication method."),
        ("What is the right order for building a household plan?", "List contacts and meeting points, plan water, food, medicine and power, then share copies and practice the plan."),
        ("Should an emergency plan stay only in one person's head?", "No. Write it down and share copies with everyone at home."),
        ("What should you agree on if phones fail?", "A physical place to meet and a check-in time."),
    ],
    (
        "A storm cuts phone service while you are at work and your children are at home. What part of your plan matters most now?",
        "The written meeting point and check-in plan, plus the card with contacts and the household's water and medicine needs.",
        "When phones fail, a known meeting place and a written card let everyone act without guessing.",
    ),
    [
        "Keeping the plan only in one person's head.",
        "Listing contacts but no meeting point.",
        "Writing the plan once and never practicing or updating it.",
    ],
    [
        "Write contacts, meeting points and a check-in plan.",
        "List water, food, medicine and power needs for two days.",
        "Share copies with everyone at home.",
        "Keep a copy in the emergency kit.",
        "Practice the plan and update it when details change.",
    ],
)

GUIDES["weather-severe-safety"] = (
    [
        "Severe weather moves fast, so know the safe move for each hazard before it arrives. For thunder and lightning, go into a substantial building or a hard-topped metal vehicle with the windows closed. Wait at least 30 minutes after the last thunder before you go outside again.",
        "Never walk or drive into flood water. Moving water can hide a washed-out road and sweep a person or car away. Follow official evacuation orders, keep a weather radio near you and call emergency services for danger to life.",
    ],
    [
        ("substantial building", "A fully enclosed building with plumbing and wiring, which is safer in lightning than a shed or shelter."),
        ("hard-topped vehicle", "A metal-roofed car or truck with windows closed, which offers protection in a thunderstorm."),
        ("flash flood", "A fast rise of water in a low place, usually after heavy rain, with little warning."),
        ("evacuation order", "An official instruction to leave an area before or during a hazard."),
    ],
    [
        ("What is a safe shelter when thunder is in the area?", "A substantial building or a hard-topped metal vehicle with the windows closed."),
        ("How long does the National Weather Service say to wait after the last thunder?", "At least 30 minutes after the last thunder before going back outside."),
        ("What do you do when a road ahead is covered by moving flood water?", "Turn around and find a safer route. Never walk or drive into flood water."),
        ("In what order do you respond to thunder or a severe warning?", "When you hear thunder or get a warning, move at once to a substantial building or hard-topped vehicle, then wait at least 30 minutes after the last thunder."),
    ],
    (
        "You are hiking and hear thunder. The trailhead parking lot is 20 minutes away and there is a picnic shelter nearby. What do you do?",
        "Get into a substantial building or hard-topped vehicle if you can reach one, and stay until at least 30 minutes after the last thunder. A picnic shelter does not protect from lightning.",
        "Lightning can strike a small open shelter. A substantial building or hard-topped vehicle is the safe choice.",
    ),
    [
        "Staying outside to finish a task when thunder starts.",
        "Walking or driving through flood water.",
        "Leaving shelter before 30 minutes after the last thunder.",
    ],
    [
        "When thunder roars, go indoors.",
        "Wait at least 30 minutes after the last thunder.",
        "Turn around at flood water; never walk or drive into it.",
        "Follow official evacuation orders and warnings.",
        "Call emergency services for danger to life.",
    ],
)

GUIDES["weather-observation-log"] = (
    [
        "A weather log trains you to compare the official forecast with what you see. Each day, write the forecast, then note clouds, wind, temperature and pressure from a safe place such as a window or porch.",
        "At the end of the day, compare your notes with what really happened. Look for signs that came before a change. The log is a learning tool only: official warnings always decide when you need to move to safety.",
    ],
    [
        ("observation log", "A daily written record of clouds, wind, temperature and pressure."),
        ("forecast verification", "Comparing your notes with what actually happened and with the official forecast."),
        ("pattern", "A change in the sky or readings that repeats before a type of weather."),
    ],
    [
        ("Why compare your weather notes with the official forecast?", "To notice how the forecast changed and which signs came before a weather change."),
        ("Is a weather log a replacement for official warnings?", "No. It is a learning tool. Official warnings come first for safety decisions."),
        ("In what order do you keep a daily weather log?", "Write the official forecast, note clouds, wind, temperature and pressure, then compare your notes with what actually happened."),
        ("What do you do when severe weather approaches while you keep your log?", "Stop observing from unsafe places, move to safety and rely on official warnings."),
    ],
    (
        "You are writing your daily log on the porch when you hear thunder. What do you do?",
        "Stop logging, go inside a safe building, and follow official warnings until it is safe to observe again.",
        "No observation is worth standing outside in lightning. Move to a safe place first.",
    ),
    [
        "Going outside to read the sky during lightning or high wind.",
        "Trusting your own notes over an official warning.",
        "Writing the log from memory at the end of the week.",
    ],
    [
        "Write the official forecast for the day.",
        "Note clouds, wind, temperature and pressure from a safe place.",
        "Compare your notes with what actually happened.",
        "Repeat for five days and look for patterns.",
        "Stop and follow official warnings during severe weather.",
    ],
)

GUIDES["security-accounts-backups"] = (
    [
        "Protect important accounts with a unique long passphrase and two-factor authentication. Two-factor adds a second proof, such as a code or security key, when you sign in. Store recovery codes offline in a private place, never in a shared chat or photo.",
        "A backup is only useful if it restores. Copy the important folder to a separate location and test opening a restored file. Record the recovery steps on a card so you can act calmly when something goes wrong.",
    ],
    [
        ("two-factor authentication", "A second sign-in step, such as a code or security key, on top of your passphrase."),
        ("recovery codes", "One-time backup codes that let you get back into an account if you lose your second factor."),
        ("passphrase", "A long private text used to unlock an account, unique to that account."),
        ("restore test", "Opening a file from a backup to prove the backup really works."),
    ],
    [
        ("What makes an account password stronger?", "A long passphrase that is unique to that account and used nowhere else."),
        ("What does two-factor authentication add at sign-in?", "A second proof, such as a one-time code or security key."),
        ("In what order do you set up a safe backup?", "Choose the important folder, copy the backup to a separate location, then test a restore before you need it."),
        ("Where should account recovery codes be stored?", "Printed or offline in a private place, not in a shared chat or photo."),
    ],
    (
        "Your email account offers two-factor authentication with recovery codes. What do you do with the codes?",
        "Print them or write them down and store them offline in a private place. Then turn on two-factor and test signing in.",
        "Recovery codes get you back in if you lose your phone or key. Offline storage keeps them safe from account snooping.",
    ),
    [
        "Using the same passphrase for several important accounts.",
        "Storing recovery codes in a shared chat or photo roll.",
        "Making a backup and never testing that it restores.",
    ],
    [
        "Use a unique long passphrase for each important account.",
        "Turn on two-factor authentication.",
        "Store recovery codes offline and private.",
        "Back up one important folder to a separate location.",
        "Test a restore and write the recovery steps on a card.",
    ],
)

GUIDES["security-incident-response"] = (
    [
        "A lost device or hacked account can expose private data fast. Write a short plan: contain, report, recover and learn. First sign out active sessions, change the passphrase and lock or locate the device. Write down what happened and when you noticed it.",
        "Report to the service and local authorities, recover from a clean tested backup and record lessons. Do not investigate or counter-attack an intruder; that can destroy evidence or make harm worse. Get a qualified security professional for a real breach.",
    ],
    [
        ("containment", "The first step that limits damage, such as signing out sessions, changing a passphrase or locking a device."),
        ("incident", "A security event such as a lost device, hacked account or leak of private data."),
        ("evidence", "Records of what happened, when and what you changed, kept for the service or authorities."),
        ("recovery", "Restoring accounts and data from a clean backup after the problem is contained."),
    ],
    [
        ("What is the first goal of an incident plan after a device is lost?", "Contain the problem: sign out sessions, change the passphrase and lock the device."),
        ("Should you keep a record of what happened and what you changed?", "Yes. Write down what happened, when you noticed it and each step you took."),
        ("In what order do you handle a hacked account or lost device?", "Notice and write down what happened, contain the loss and report it, then restore, check and record lessons."),
        ("What is the safe reply to a caller who offers to recover your hacked account for a fee?", "Refuse, contact the service directly and report the scam."),
    ],
    (
        "Your laptop is missing and your email password may be saved on it. What do you do first?",
        "From another trusted device, sign out active sessions, change the email passphrase and report the loss to the service and local authorities.",
        "Containment limits what a finder can reach. Reporting and changing keys preserve control of the account.",
    ),
    [
        "Trying to track or counter-attack the intruder yourself.",
        "Reusing the same password after a breach.",
        "Paying a stranger who calls to recover your account.",
    ],
    [
        "Write down what happened and when.",
        "Contain the loss: lock, sign out sessions, change the passphrase.",
        "Report to the service and local authorities.",
        "Recover from a clean tested backup.",
        "Record lessons and get qualified help for a real breach.",
    ],
)

GUIDES["planning-emergency-kit"] = (
    [
        "A household emergency kit holds the supplies you need for several days. Plan water and food first, then light, a radio, first aid, medicines and copies of important papers. Ready.gov advises at least one gallon of water per person per day for several days.",
        "A kit only helps if it is ready to use. Label items and set a review date each year. Replace expired items and discard any can that is swollen, dented or leaking. Follow local health advice for water and medicine storage you are unsure of.",
    ],
    [
        ("emergency kit", "Supplies stored for a household to use for several days during an emergency."),
        ("review date", "A date set to check the kit, replace expired items and rotate supplies."),
        ("rotation", "Using and replacing stored water and food in date order so nothing expires unused."),
    ],
    [
        ("How much water does Ready.gov advise storing per person for drinking and sanitation?", "At least one gallon per person per day for several days."),
        ("Does an emergency kit need to be checked after it is packed?", "Yes. Check it on a set review date and replace expired or damaged items each year."),
        ("In what order do you build a household emergency kit?", "Plan water and food for several days, collect light, radio, first aid and medicines, then label items and set a yearly review date."),
        ("What does Ready.gov advise for a swollen, dented or corroded can in your kit?", "Discard it. Do not use cans that are swollen, dented or corroded."),
    ],
    (
        "During your yearly kit check you find a swollen can of food and expired medicine. What do you do?",
        "Discard the swollen can and replace the expired medicine as directed by a doctor or pharmacist. Update the review date on the kit.",
        "Swollen cans can hold dangerous germs, and expired medicine may be weak or harmful. Replacing them keeps the kit reliable.",
    ),
    [
        "Packing the kit once and never checking it.",
        "Storing unsafe water with no clean cover or rotation date.",
        "Keeping swollen, dented or leaking cans in the kit.",
    ],
    [
        "Store at least one gallon of water per person per day.",
        "Add food, light, radio, first aid and medicines.",
        "Label every item and set a yearly review date.",
        "Discard swollen, dented or leaking cans.",
        "Follow local health advice for water and medicine storage.",
    ],
)

GUIDES["planning-communication-drills"] = (
    [
        "A contact plan lists who to call, where to meet and an out-of-area contact. An out-of-area contact can pass messages when local phone lines are busy or down. Agree who checks in and when, then practice the plan twice a year.",
        "Keep the plan in the kit and post a copy at home. Practice by reading the plan, walking to the meeting place and checking in. Never enter a hazard to reach a meeting point; stay put and call emergency services if someone is hurt.",
    ],
    [
        ("out-of-area contact", "A contact outside your local area who can pass messages when local phone lines are busy."),
        ("meeting place", "An agreed physical place to go when household members are apart in an emergency."),
        ("check-in time", "The agreed time when each person confirms they are safe."),
        ("drill", "A planned practice run of the contact plan in normal conditions."),
    ],
    [
        ("When phone service fails during an outage, what is the first step in your communication plan?", "Follow the written plan: go to the agreed meeting place and try the out-of-area contact."),
        ("Why is an out-of-area contact useful in a local emergency?", "They can pass messages when local lines are busy or down."),
        ("How often should a household practice its emergency plan?", "Twice a year, so everyone can act faster in a real emergency."),
        ("In what order do you run a household check-in drill?", "Read the written plan together, walk to the meeting place, then check in and note one improvement."),
    ],
    (
        "Phones are down after a storm. Your plan says to meet at a neighbor's porch, but trees are down across the road. What do you do?",
        "Stay where you are safe, call emergency services if anyone is hurt, and use the planned check-in contact or alternate meeting place instead of entering the hazard.",
        "No meeting point is worth walking into danger. The plan exists to keep people safe, not to force a route.",
    ),
    [
        "Storing the plan only on a phone.",
        "Having no out-of-area contact.",
        "Walking into a hazard to reach a meeting point.",
    ],
    [
        "Write contacts, meeting places and an out-of-area contact.",
        "Agree who checks in and when.",
        "Keep a paper copy in the kit.",
        "Practice the plan twice a year.",
        "Stay put and call for help rather than enter a hazard.",
    ],
)

GUIDES["planning-continuity-review"] = (
    [
        "A two-week continuity plan looks at water, food, medicine, power, money and contacts for your whole household. List what each need takes for fourteen days, then mark the biggest gaps. Fix one small gap at a time instead of trying to solve everything at once.",
        "Some power and fuel choices are unsafe indoors. Never store fuel inside the home or run a fuel generator in any enclosed space. Review the sheet with everyone at home, check local rules for storage and follow official advice for power cuts and evacuations.",
    ],
    [
        ("continuity plan", "A household plan for water, food, medicine, power, money and contacts for two weeks."),
        ("gap", "A need the plan does not yet cover, such as no backup power for medicine."),
        ("fuel storage", "Keeping fuel safely, by local rules, outside living spaces and away from ignition sources."),
    ],
    [
        ("Which list best fits a two-week household continuity plan?", "Water, food, medicine, power, money and contacts."),
        ("Should a continuity review try to fix every gap at once?", "No. Pick one or two small fixes at a time and review them with the household."),
        ("In what order do you run a continuity review?", "List needs for two weeks, mark the biggest gaps, then fix one gap and review it with the household."),
        ("What is the safe reply when a neighbor plans to store fuel cans in a hallway and test a generator inside the garage?", "No. Fuel-burning equipment can release carbon monoxide. Keep it outdoors and fuel by local storage rules."),
    ],
    (
        "A neighbor wants to test a fuel generator in the garage and keep spare fuel cans in the hallway. What do you say?",
        "Do not do it. A generator in a garage can fill the home with carbon monoxide, and fuel indoors is a fire risk. Run it outdoors away from doors and windows and store fuel by local rules.",
        "Carbon monoxide is invisible and deadly. The safe place for a generator and fuel is outdoors and outside living areas.",
    ),
    [
        "Storing fuel indoors or in a hallway.",
        "Running a fuel generator in a garage, basement or near a window.",
        "Planning only for power and ignoring medicine or contacts.",
    ],
    [
        "List water, food, medicine, power, money and contacts for fourteen days.",
        "Mark the two biggest gaps with a star.",
        "Choose one small fix and who will do it.",
        "Keep fuel outdoors by local rules and run generators outdoors only.",
        "Review the plan with everyone at home and follow official advice for power cuts.",
    ],
)

GUIDES["security-authorized-testing"] = (
    [
        "Security testing is legal and useful only with clear permission. Agree in writing which systems are in scope, which tests are allowed and when you may test. A public website or a neighbor's router is never yours to test without permission.",
        "Test gently so people who depend on a service are not disrupted. Never touch public or emergency systems. Report findings privately to the owner with clear steps to fix the problem, and keep the details out of public posts.",
    ],
    [
        ("authorization", "Written permission from the owner that lists what you may test and when."),
        ("scope", "The exact systems, times and kinds of tests that the permission covers."),
        ("disruption", "A test that slows, stops or damages a service that people use."),
        ("responsible disclosure", "Reporting a finding privately to the owner so it can be fixed before public talk."),
    ],
    [
        ("What do you need before testing a neighbor's router?", "Written permission that lists the devices and the tests allowed."),
        ("May you test any public website if you do not get caught?", "No. Testing without permission breaks the law and can disrupt a service."),
        ("What is the right order for an authorized security test?", "Agree scope and get written permission, test only the allowed systems gently, then report findings privately with clear fixes."),
        ("What must a security test have before it starts?", "Permission from the owner and a clear written scope."),
    ],
    (
        "A friend asks you to test their home router and show them what an attacker could see. What do you do first?",
        "Write a short scope sheet and get their written permission that names the router, the tests allowed and the time window.",
        "Written permission and scope keep the test legal and safe. It also makes the final report clear and useful.",
    ),
    [
        "Testing a system because it is easy or public.",
        "Scanning public or emergency systems during a test.",
        "Publishing findings before the owner has a chance to fix them.",
    ],
    [
        "Get written permission that names the owner and systems.",
        "Limit tests to the agreed scope and time.",
        "Test gently and avoid disruption.",
        "Report findings privately with clear fixes.",
        "Stop before testing any system you do not own.",
    ],
)
