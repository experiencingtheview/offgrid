"""Hazard explanations with a why, recognition signs, safe steps, and a stop line.

Each card names an official public source and the date the source link was
checked (2026-12-21). OffGrid does not fetch these pages at runtime and does
not replace local law, a qualified professional, or emergency services.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

CHECKED_ON = "2026-12-21"

SAFETY_CARDS: Dict[str, Dict[str, Any]] = {
    "propane": {
        "id": "propane",
        "title": "Propane and other fuel gas",
        "why": "Propane is heavier than air, can collect in low places, and can ignite or explode near a spark or flame. A leak can also replace air and cause suffocation.",
        "recognize": [
            "Rotten-egg smell, hissing sound, or visible frost or damage at a hose or fitting",
            "Headache, dizziness, or nausea in a closed space",
            "Gas alarm sounding or a pilot light that will not stay lit",
        ],
        "safe_procedure": [
            "Do not touch electrical switches, light matches, or start any engine.",
            "Leave the area and move people and animals to fresh air.",
            "If it is safe, shut the tank valve from outside. Ask the propane supplier or fire service for help.",
            "For a suspected leak or fire, call your local emergency number from a safe place.",
        ],
        "stop_line": "STOP AND GET HELP: for leaks, damaged tanks or hoses, or any repair to a fixed propane system, keep back and call a qualified propane technician or your local fire service. Do not test fittings with a flame.",
        "sources": [
            {
                "authority": "NFPA",
                "title": "NFPA 58, Liquefied Petroleum Gas Code (current edition 2024)",
                "url": "https://www.nfpa.org/58",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "Oregon OSHA",
                "title": "Liquefied petroleum gases safety topic",
                "url": "https://osha.oregon.gov/Pages/topics/liquefied-petroleum-gases.aspx",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "fuel_storage": {
        "id": "fuel_storage",
        "title": "Stored fuel, propane, and generator exhaust",
        "why": "Propane, gasoline, diesel, and kerosene can catch fire or explode. Fuel-burning engines and heaters also make carbon monoxide, an invisible gas that can kill.",
        "recognize": [
            "Fuel smell, leaking hose or fitting, or a damaged or rusty tank",
            "A generator, heater, or engine running near a door, window, or vent",
            "Headache, dizziness, or nausea in a closed space near fuel-burning equipment",
        ],
        "safe_procedure": [
            "Keep flames, sparks, and smoking away from fuel and fuel vapors.",
            "Run generators and fuel-burning heaters outdoors only, away from openings and vents.",
            "Do not store fuel inside living space or near a heat source. Follow local rules.",
            "For a leak or suspected carbon monoxide exposure, move to fresh air and call your local emergency number.",
        ],
        "stop_line": "STOP AND GET HELP: for a fuel leak, damaged tank or hose, or anyone sick near fuel-burning equipment, move to fresh air and call your local emergency number. Do not repair a fixed fuel system yourself; call a qualified technician.",
        "sources": [
            {
                "authority": "NFPA",
                "title": "NFPA 58, Liquefied Petroleum Gas Code (current edition 2024)",
                "url": "https://www.nfpa.org/58",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "CDC",
                "title": "Carbon Monoxide (CO) Poisoning Basics",
                "url": "https://www.cdc.gov/carbon-monoxide/about/index.html",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "Oregon OSHA",
                "title": "Liquefied petroleum gases safety topic",
                "url": "https://osha.oregon.gov/Pages/topics/liquefied-petroleum-gases.aspx",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "carbon_monoxide": {
        "id": "carbon_monoxide",
        "title": "Carbon monoxide (CO)",
        "why": "Carbon monoxide is an invisible, odorless gas made when fuel burns. It can build up indoors and poison people and animals without warning.",
        "recognize": [
            "Headache, dizziness, weakness, nausea, vomiting, sleepiness, or confusion",
            "People or pets get sick only in one space or get better after going outside",
            "A fuel-burning stove, heater, generator, or engine is running nearby",
        ],
        "safe_procedure": [
            "Get everyone into fresh air and then call your local emergency number.",
            "Do not go back inside until emergency staff say it is safe.",
            "Run generators and fuel-burning equipment outdoors only, away from doors, windows, and vents.",
            "Test and replace CO alarms as the maker instructs.",
        ],
        "stop_line": "STOP AND GET HELP: if anyone is confused, sleepy, vomiting, or has passed out, treat it as an emergency. Move them to fresh air and call your local emergency number.",
        "sources": [
            {
                "authority": "CDC",
                "title": "Carbon Monoxide (CO) Poisoning Basics",
                "url": "https://www.cdc.gov/carbon-monoxide/about/index.html",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "U.S. Consumer Product Safety Commission",
                "title": "Carbon Monoxide Information Center",
                "url": "https://www.cpsc.gov/Safety-Education/Safety-Education-Centers/Carbon-Monoxide-Information-Center",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "electrical": {
        "id": "electrical",
        "title": "Electrical and battery power",
        "why": "Live electricity can shock, burn, or start a fire. Batteries can supply high current even when the main power is off, and low-voltage arcs can still burn skin or ignite clothing.",
        "recognize": [
            "Exposed wires, missing covers, burn marks, or a hot or buzzing device",
            "Wet hands, wet floor, or damaged insulation near power",
            "A battery that is swollen, leaking, hot, or giving off a smell",
        ],
        "safe_procedure": [
            "Do not touch a person who is still in contact with live electricity. Turn power off at a safe point first.",
            "Keep water away from electrical parts and do not bypass a fuse or breaker.",
            "Use a qualified electrician for mains wiring, panel work, and fixed battery installations.",
            "For a battery fire, get away and call your local emergency number.",
        ],
        "stop_line": "STOP AND GET HELP: do not open a mains panel, work on live wires, or touch a swollen or leaking battery. Ask a qualified electrician or the battery maker.",
        "sources": [
            {
                "authority": "OSHA",
                "title": "Electrical safety and health topics",
                "url": "https://www.osha.gov/electrical",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "falls": {
        "id": "falls",
        "title": "Roof, ladder, and fall hazards",
        "why": "Falls from a roof or ladder can cause serious injury or death. Wet, mossy, or sloped surfaces make a small slip much worse.",
        "recognize": [
            "Roof work, a ladder, or reaching above your shoulders",
            "Wet, windy, icy, or dark conditions",
            "No stable footing and no second person nearby",
        ],
        "safe_procedure": [
            "Stay off the roof when it is wet, icy, or windy.",
            "Use a stable ladder on firm level ground and keep three points of contact.",
            "Ask a helper to hold the ladder and keep the area clear.",
            "Hire a qualified person for roof repairs or any work near power lines.",
        ],
        "stop_line": "STOP AND GET HELP: do not go on a roof alone, in bad weather, or near power lines. Stay on the ground and call a qualified person. For a fall emergency, call your local emergency number.",
        "sources": [
            {
                "authority": "OSHA",
                "title": "Fall Protection overview",
                "url": "https://www.osha.gov/fall-protection",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "rainwater": {
        "id": "rainwater",
        "title": "Harvested rainwater and stored water",
        "why": "Rainwater can carry germs, bird and animal waste, and chemicals from the roof. Stored water can also grow algae or mosquitos, and a full tank can be heavy or tip over.",
        "recognize": [
            "Water used for drinking, cooking, bathing, or on food plants",
            "Dirty roof, gutters, or screens; visible algae; bad smell",
            "Standing water with mosquito larvae; a tank that moves or bulges when full",
        ],
        "safe_procedure": [
            "Use rainwater for plants and washing only unless you test and treat it.",
            "Keep gutters and screens clean and keep a first-flush diverter in use.",
            "Ask your local health department about testing and treatment for drinking water.",
            "Support and secure the tank and route overflow away from the foundation.",
        ],
        "stop_line": "STOP AND GET HELP: do not drink untreated rainwater. If you plan to drink, cook, or bathe with it, test and treat it with advice from your local health department. If someone is sick after drinking it, call your local emergency number.",
        "sources": [
            {
                "authority": "CDC",
                "title": "Collecting Rainwater and Your Health: An Overview",
                "url": "https://www.cdc.gov/drinking-water/about/collecting-rainwater-and-your-health-an-overview.html",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "U.S. EPA",
                "title": "Soak Up the Rain: Rain Barrels",
                "url": "https://www.epa.gov/soakuptherain/soak-rain-rain-barrels",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "salvage": {
        "id": "salvage",
        "title": "Salvage and scrap handling",
        "why": "Salvaged parts can have sharp edges, heavy weights, leftover fuel or chemicals, asbestos, or hidden electrical charge. Traffic and unstable piles cause serious injuries.",
        "recognize": [
            "Torn metal, glass, needles, or unknown powders or liquids",
            "Parts holding a spring, pressure, fuel, or a battery",
            "Working beside a road, in a bin, or on a pile that can shift",
        ],
        "safe_procedure": [
            "Ask the site owner or staff where you may go and what you may take. Follow their rules.",
            "Wear cut-resistant gloves, eye protection, and sturdy shoes. Lift with help or a cart.",
            "Do not open sealed containers or take unknown liquids or pressurized parts.",
            "Wash hands and change clothes before eating.",
        ],
        "stop_line": "STOP AND GET HELP: never enter a closed site, climb into a bin, or cut open a sealed or pressurized part. If you find asbestos, chemicals, or a suspected explosive, keep back and tell the site owner or your local emergency number.",
        "sources": [
            {
                "authority": "OSHA",
                "title": "Electrical safety and health topics (hidden energy and battery hazards)",
                "url": "https://www.osha.gov/electrical",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "community_watch": {
        "id": "community_watch",
        "title": "Community alerts and personal safety",
        "why": "Neighborhood alerts can help people stay aware, but they can also spread fear, expose a neighbor's location, or put someone in danger if people confront a stranger.",
        "recognize": [
            "A message that asks you to confront or follow someone",
            "A request to share a camera feed, image, or plate number",
            "A pattern with no clear source or a claim that everyone is in danger",
        ],
        "safe_procedure": [
            "Share patterns and counts only, not camera feeds, faces, or exact home locations.",
            "For a crime in progress or danger to life, call your local emergency number.",
            "Report suspicious activity to local police or a trusted neighbor group; do not confront anyone.",
            "Check a claim before you share it and respect a neighbor's opt-out.",
        ],
        "stop_line": "STOP AND GET HELP: do not confront a stranger, share camera feeds, or post someone's location. For danger now, call your local emergency number.",
        "sources": [
            {
                "authority": "Ready.gov",
                "title": "Make A Plan: emergency alerts and warnings",
                "url": "https://www.ready.gov/plan",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "boot_usb": {
        "id": "boot_usb",
        "title": "Booting a computer from USB or disc",
        "why": "Changing the boot order can start the wrong drive or erase a disk if you pick an install option on a computer with data you still need.",
        "recognize": [
            "You are about to change the boot menu or BIOS/UEFI settings",
            "The computer holds files, photos, or keys that are not backed up",
            "You are unsure which drive is the USB stick and which is the internal disk",
        ],
        "safe_procedure": [
            "Back up the computer first or remove any disk with data you cannot lose.",
            "Use a trusted live operating system from the maker or a known project.",
            "Choose the one-time boot menu and pick the USB entry, not an install or format choice.",
            "Take the USB out before normal shutdown if the tool asks.",
        ],
        "stop_line": "STOP AND GET HELP: if you cannot tell the internal disk from the USB stick, or the machine holds data that is not backed up, stop. Ask someone who has done it before, and do not choose any erase or install option.",
        "sources": [
            {
                "authority": "NIST",
                "title": "SP 800-88 Rev. 2, Guidelines for Media Sanitization (media handling)",
                "url": "https://csrc.nist.gov/pubs/sp/800/88/r2/final",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "radio": {
        "id": "radio",
        "title": "Radio bulletins and emergency calls",
        "why": "A radio or mesh bulletin reaches only people listening on that network. It is not an emergency dispatch service.",
        "recognize": [
            "A medical emergency, fire, crime in progress, or someone missing",
            "A message with a name, phone number, or medical detail that should stay private",
            "A message that is too long for the radio or repeats an unconfirmed rumor",
        ],
        "safe_procedure": [
            "Call your local emergency number first in an emergency. Use the radio to tell neighbors what you safely can.",
            "Keep messages short and free of private details unless the person agrees.",
            "Label the source and time of road, water, and help updates; remove expired items.",
            "Keep an emergency plan and check on a neighbor when it is safe.",
        ],
        "stop_line": "STOP AND GET HELP: a mesh bulletin never replaces an emergency call. For danger to life, call your local emergency number. Do not publish someone's private details or exact location on a shared channel.",
        "sources": [
            {
                "authority": "Ready.gov",
                "title": "Make A Plan: emergency alerts and warnings",
                "url": "https://www.ready.gov/plan",
                "checked_on": CHECKED_ON,
            }
        ],
    },
    "mentoring": {
        "id": "mentoring",
        "title": "Learning practical skills with a mentor",
        "why": "A learner can copy a confident mistake. Hands-on practice with tools, fuel, water, or power can cause injury if nobody checks the setup.",
        "recognize": [
            "The task involves live power, fuel, flame, a vehicle jack, a roof, or a power tool",
            "The learner has not shown the safe setup and stop steps",
            "Nobody is watching, or the right safety gear is missing",
        ],
        "safe_procedure": [
            "Read the hazard card together and have the learner repeat the stop line.",
            "Show the safe setup, then watch the learner do it with a stop signal.",
            "Use the right safety gear, keep a first-aid kit nearby, and stay within the law.",
            "Sign off only when the learner can explain and show the safe step.",
        ],
        "stop_line": "STOP AND GET HELP: do not sign off on live power, fuel, flame, lifting, or roof work until a qualified person checks the setup. If someone is hurt, call your local emergency number.",
        "sources": [
            {
                "authority": "OSHA",
                "title": "Electrical safety and health topics",
                "url": "https://www.osha.gov/electrical",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "OSHA",
                "title": "Fall Protection overview",
                "url": "https://www.osha.gov/fall-protection",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "solar_cooking": {
        "id": "solar_cooking",
        "title": "Solar cooking and food safety",
        "why": "A solar cooker heats slowly and may not reach a safe temperature on a cloudy, windy, or cold day. Bacteria grow fast between 40 F and 140 F (4 C and 60 C), and undercooked food can make people sick.",
        "recognize": [
            "Food has stayed between 40 F and 140 F for more than 2 hours (1 hour above 90 F)",
            "Poultry, ground meat, leftovers, or egg dishes have not reached the safe minimum internal temperature on a food thermometer",
            "The sky is cloudy, the cooker is in shade, or the sun is going down before the food is done",
        ],
        "safe_procedure": [
            "Keep cold food at 40 F or below until it goes into the cooker. Keep cooked food at 140 F or above, or refrigerate it within 2 hours (1 hour above 90 F).",
            "Use a food thermometer and check the thickest part. Cook poultry to 165 F, ground meat to 160 F, whole cuts and fish to 145 F (with a 3 minute rest for meat), and leftovers or egg dishes to 165 F or 160 F.",
            "Never partly cook food in a solar cooker and finish it later. Cook it fully in one go, or use another safe cooking method.",
            "When in doubt, throw it out. Do not taste food that sat too long in the danger zone.",
        ],
        "stop_line": "STOP AND GET HELP: use a food thermometer before eating. If food did not reach its safe minimum temperature, or sat in the 40 F to 140 F danger zone too long, do not eat it. For suspected food poisoning, call your local emergency number or poison service.",
        "sources": [
            {
                "authority": "USDA FSIS",
                "title": "Safe Minimum Internal Temperature Chart",
                "url": "https://www.fsis.usda.gov/food-safety/safe-food-handling-and-preparation/food-safety-basics/safe-temperature-chart",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "USDA FSIS",
                "title": "\"Danger Zone\" (40 F - 140 F)",
                "url": "https://www.fsis.usda.gov/food-safety/safe-food-handling-and-preparation/food-safety-basics/danger-zone-40f-140f",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "vehicle_dwelling": {
        "id": "vehicle_dwelling",
        "title": "Vehicle dwelling: carbon monoxide, ventilation, and local rules",
        "why": "Carbon monoxide from engines, heaters, and stoves can build up inside a vehicle and kill without warning. Parking and overnight-stay rules also vary by place and can change.",
        "recognize": [
            "A fuel-burning heater, camp stove, lantern, or engine is running in or near the vehicle",
            "Headache, dizziness, sleepiness, nausea, or confusion inside the vehicle, or symptoms that improve in fresh air",
            "No working CO alarm, sealed windows with no fresh air, or an unclear parking rule",
        ],
        "safe_procedure": [
            "Never sleep with a fuel-burning heater or stove running inside a vehicle. Do not idle the engine while sleeping.",
            "Install and test a battery-powered CO alarm inside the sleeping area. Get to fresh air and call your local emergency number if it sounds or someone feels sick.",
            "Cook outside with fuel, or use a safe electric appliance while awake with ventilation. Have a qualified mechanic check exhaust leaks.",
            "Check current local rules for overnight parking, occupancy, waste, and fire bans. Ask permission on private land; do not camp where it is posted.",
        ],
        "stop_line": "STOP AND GET HELP: if anyone has symptoms of carbon monoxide poisoning, move to fresh air and call your local emergency number. This is not legal advice. Check current local rules with the land manager or local authority before you stay.",
        "sources": [
            {
                "authority": "CDC",
                "title": "Carbon Monoxide (CO) Poisoning Basics",
                "url": "https://www.cdc.gov/carbon-monoxide/about/index.html",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "U.S. Consumer Product Safety Commission",
                "title": "Portable Heaters and Camping Equipment",
                "url": "https://www.cpsc.gov/Safety-Education/Safety-Education-Centers/Carbon-Monoxide-Information-Center/Portable-Heaters--Camping-Equipment",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "fire_evacuation": {
        "id": "fire_evacuation",
        "title": "Home fire and evacuation drills",
        "why": "A house fire can fill a home with smoke and become deadly in minutes. People who have practiced two ways out and a meeting place are more likely to get out safely.",
        "recognize": [
            "Smoke alarm sounding, smell of smoke, or visible flame",
            "A room with only one known exit or an exit blocked by stored items",
            "No meeting place or no plan for who calls for help",
        ],
        "safe_procedure": [
            "Make a written escape plan with two ways out of every room and a safe meeting place outside.",
            "Practice the drill at least twice a year. Practice staying low, but never make real smoke or flame for a drill.",
            "If a door is hot, do not open it. Use another way out. Once outside, stay outside and never go back in.",
            "Test smoke alarms twice a year and replace batteries as the maker says. Call your local emergency number from a safe place.",
        ],
        "stop_line": "STOP AND GET HELP: for a real fire or smoke, get everyone out, stay out, and call your local emergency number. Do not go back inside for people or things. Tell firefighters if someone is missing.",
        "sources": [
            {
                "authority": "Ready.gov",
                "title": "Practice Your Home Fire Escape Plan",
                "url": "https://www.ready.gov/home-fire-escape-plan",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "Ready.gov",
                "title": "Evacuation",
                "url": "https://www.ready.gov/evacuation",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "flood": {
        "id": "flood",
        "title": "Floods and moving water",
        "why": "Flood water can be deeper and faster than it looks, can hide debris and live electricity, and can carry germs or chemicals. Floods can cut off roads and bridges without warning.",
        "recognize": [
            "Water on a road, path, bridge, or low area, or a barricade across a road",
            "Official flood watch or warning, or local officials telling people to move",
            "Water rising near power lines, electrical outlets, or a building's lower level",
        ],
        "safe_procedure": [
            "Follow official local alerts. Move to higher ground or a safe shelter when told, or when you are in a flood-prone area.",
            "Do not walk, swim, or drive through flood water. Turn around and take another route. Stay off bridges over fast-moving water.",
            "Never touch electrical equipment while wet or standing in water. If a shutoff is dry and safe to reach, turn off utilities only when told to do so.",
            "Keep an emergency kit with water, food, medicines, a torch, a radio, and documents ready to go.",
        ],
        "stop_line": "STOP AND GET HELP: do not walk, swim, or drive through flood water. If water is rising around you, move to the highest safe level and call your local emergency number. If your car is trapped in moving water, stay inside or get on the roof if water rises inside.",
        "sources": [
            {
                "authority": "Ready.gov",
                "title": "Floods",
                "url": "https://www.ready.gov/floods",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "FEMA",
                "title": "7 Flood Safety Tips",
                "url": "https://www.fema.gov/blog/7-flood-safety-tips",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "radio_station": {
        "id": "radio_station",
        "title": "Community radio: licences and transmitting rules",
        "why": "Broadcasting on a frequency without the right licence or at the wrong power can interfere with emergency and public safety radio, and can lead to legal penalties.",
        "recognize": [
            "You plan to transmit on FM, AM, or another broadcast band without written licence details",
            "You want to raise power, change frequency, or move an antenna without checking the rules",
            "Your source for the rule is a forum post or an old page instead of the current regulator",
        ],
        "safe_procedure": [
            "Check the current rules of the radio regulator for your country and area before you buy or transmit. This tool is not legal advice.",
            "Record your licence or permission details, call sign, frequency, power limit, and antenna rules, and keep them with the station log.",
            "Ask the regulator or a qualified local advisor about music licences, station identification, emergency alerts, and antenna safety.",
            "Keep a copy of the current rules with the station and repeat the check when rules or equipment change.",
        ],
        "stop_line": "STOP AND GET HELP: this is not legal advice. Do not transmit on any frequency or at any power that is not allowed by your current licence or local rules. Contact the radio regulator or a qualified local advisor before you build or broadcast.",
        "sources": [
            {
                "authority": "Federal Communications Commission",
                "title": "Low Power FM (LPFM) Broadcast Radio Stations",
                "url": "https://www.fcc.gov/media/radio/lpfm",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "eCFR",
                "title": "47 CFR 73.853 Licensing requirements and service",
                "url": "https://www.ecfr.gov/current/title-47/section-73.853",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "water_rules": {
        "id": "water_rules",
        "title": "Water rights and local water rules",
        "why": "Water use and water rights are mostly set by state, tribal, country, or local law. Rules for wells, surface water, rainwater harvesting, and storage can differ by place and can change.",
        "recognize": [
            "You plan to take water from a stream, lake, spring, well, or shared supply",
            "You plan to store, sell, or move water beyond your own land",
            "Your only source for the rule is a neighbor, a forum, or an old handout",
        ],
        "safe_procedure": [
            "Use this tool to learn what questions to ask, not as a legal answer. Check current law with your water agency, tribal authority, county office, or a qualified local advisor.",
            "Record the source, link, date, and who you spoke with. Re-check when you move, add a well, or change how much water you take or store.",
            "Ask about permits, limits, priority dates, shared sources, and rules for storing water.",
            "Do not take water from a closed or protected source, and do not change a shared system without permission.",
        ],
        "stop_line": "STOP AND GET HELP: this is not legal advice. Do not build a well, divert water, or store or move water until you check the current rules with your water authority or a qualified local advisor.",
        "sources": [
            {
                "authority": "U.S. National Park Service",
                "title": "Water Law and the National Park Service",
                "url": "https://www.nps.gov/articles/water-law.htm",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "U.S. Geological Survey",
                "title": "Water Laws and Concepts (Circular 629)",
                "url": "https://pubs.usgs.gov/publication/cir629",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "machinery": {
        "id": "machinery",
        "title": "Machinery and temporary repairs",
        "why": "Moving machine parts can crush, cut, or pull in fingers, hair, and clothing. A temporary repair can fail under load or release stored energy, fuel, or electricity.",
        "recognize": [
            "A guard is missing or a safety switch is bypassed",
            "Smoke, sparking, fuel smell, unusual noise, a leak, or a part that moves or cracks under load",
            "A temporary repair with wire, tape, glue, or a wrong part is still in use",
        ],
        "safe_procedure": [
            "Stop the machine and disconnect power or fuel before you look at it. Use lockout/tagout when available.",
            "Never bypass a guard, fuse, breaker, or safety switch. Keep hands away from moving parts and wait for them to stop.",
            "Use a temporary repair only to move the machine to a safe place or until a qualified person checks it. Label it clearly and remove it from service if it fails a check.",
            "Ask a qualified technician for electrical, fuel, pressure, brake, or structural faults.",
        ],
        "stop_line": "STOP AND GET HELP: stop using the machine and keep back if there is sparking, smoke, fuel smell, leaking fluid, a cracked frame, or failing brakes. Do not bypass a guard or safety switch. Ask a qualified technician.",
        "sources": [
            {
                "authority": "OSHA",
                "title": "Machine Guarding",
                "url": "https://www.osha.gov/machine-guarding",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "OSHA",
                "title": "Control of Hazardous Energy (Lockout/Tagout)",
                "url": "https://www.osha.gov/control-hazardous-energy",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "solar_panel": {
        "id": "solar_panel",
        "title": "Solar panels and DC wiring",
        "why": "Solar panels make electricity whenever light hits them, so wiring can stay live even when the switch is off. Damaged glass, wet connections, and roof work can cause shocks, burns, fires, or falls.",
        "recognize": [
            "Cracked or chipped glass, browned cells, loose mounts, or scorched cables",
            "Water leaking around the roof, junction box, or inverter",
            "A reading that is much higher or lower than the panel label, or a hot smell",
        ],
        "safe_procedure": [
            "Look from the ground. Do not climb on a roof or touch panels while they are wet or damaged.",
            "Cover panels with an opaque cover before touching DC wiring, and use a qualified electrician for live work.",
            "Use a meter rated for DC voltage and current. Keep leads and hands dry.",
            "Keep panels clear of shade and debris, and check mounts after storms. Ask a qualified installer for repairs.",
        ],
        "stop_line": "STOP AND GET HELP: stop if you see smoke, arcing, a hot smell, damaged cables, or water near electrical parts. Keep people away and call a qualified electrician or your local emergency number for fire or danger. Never climb on a roof or work on live DC wiring alone.",
        "sources": [
            {"authority": "U.S. Department of Energy", "title": "Homeowner's Guide to Solar", "url": "https://www.energy.gov/cmei/systems/homeowners-guide-solar", "checked_on": CHECKED_ON},
            {"authority": "U.S. Occupational Safety and Health Administration", "title": "Solar Energy: Electrical Hazards", "url": "https://www.osha.gov/green-jobs/solar/electrical", "checked_on": CHECKED_ON},
            {"authority": "Queensland Electrical Safety Office", "title": "Solar PV systems", "url": "https://www.electricalsafety.qld.gov.au/electrical-safety-home/solar-pv-systems", "checked_on": CHECKED_ON},
        ],
    },
    "pest_response": {
        "id": "pest_response",
        "title": "Pests, bites, and safe response",
        "why": "Some pests spread disease or cause allergic reactions. Pesticides and home remedies can also harm people, pets, and helpful insects when used wrongly.",
        "recognize": [
            "Bites, stings, a rash, or trouble breathing after contact with an insect or animal",
            "Droppings, gnaw marks, shed skins, bites on skin, or holes in food packages",
            "A nest near a door, in a vehicle, or in a wood pile",
        ],
        "safe_procedure": [
            "Do not touch or corner a pest. Keep children and pets away from the area.",
            "For ticks, use fine tweezers and pull straight up; do not crush or burn a tick. Ask a clinician if you feel unwell.",
            "Do not sweep or vacuum rodent droppings. Wear gloves and wet the area with a disinfectant first, as CDC says.",
            "Remove food, water, and shelter. Use only EPA-registered products exactly as the label says, or ask a qualified pest professional.",
        ],
        "stop_line": "STOP AND GET HELP: call your local emergency number now for trouble breathing, swelling of the face or throat, or a severe sting reaction. Do not use a pesticide indoors that is labeled for outdoor use. This is not medical advice.",
        "sources": [
            {"authority": "U.S. Centers for Disease Control and Prevention", "title": "Preventing Tick Bites", "url": "https://www.cdc.gov/ticks/avoid/on_people.html", "checked_on": CHECKED_ON},
            {"authority": "U.S. Centers for Disease Control and Prevention", "title": "How to Clean Up After Rodents", "url": "https://www.cdc.gov/healthy-pets/rodent-control/clean-up.html", "checked_on": CHECKED_ON},
            {"authority": "U.S. Environmental Protection Agency", "title": "Do's and Don'ts of Pest Control", "url": "https://www.epa.gov/safepestcontrol/dos-and-donts-pest-control", "checked_on": CHECKED_ON},
            {"authority": "U.S. Centers for Disease Control and Prevention", "title": "About Bed Bugs", "url": "https://www.cdc.gov/parasites/bedbugs/faqs.html", "checked_on": CHECKED_ON},
        ],
    },
    "preservation": {
        "id": "preservation",
        "title": "Canning, pickling, and fermenting food",
        "why": "Low-acid foods and badly fermented or canned food can grow botulinum toxin, which is deadly and can be present with no bad smell or taste. Untested recipes, wrong acidity, and unsafe methods are common causes of serious illness.",
        "recognize": [
            "A bulging, leaking, cracked, or badly sealed jar or container",
            "Cloudy liquid, mold, slime, or a bad smell in canned or fermented food",
            "A recipe or method that is not from USDA, NCHFP, FDA, CDC, or a university extension",
            "Low-acid vegetables, meat, fish, or soup processed in a boiling-water canner or open kettle",
        ],
        "safe_procedure": [
            "Use only a current tested recipe from USDA/NCHFP or a university extension. Follow amounts, acidity, jar size, altitude, and process exactly.",
            "Use pressure canning for low-acid food and boiling-water canning only for tested high-acid food. Never use oven, open-kettle, microwave, dishwasher, or sun canning.",
            "For fermentation, keep vegetables fully under the brine, use food-grade containers, and do not reduce the salt in a tested recipe.",
            "Do not taste food from a bulging, leaking, or bad-smelling container. When in doubt, throw it out and clean the area safely.",
        ],
        "stop_line": "STOP AND GET HELP: do not eat or taste food that is bulging, leaking, moldy, slimy, or smells bad. If someone has trouble breathing, trouble swallowing, double vision, or weakness after eating preserved food, call your local emergency number now. This is not medical advice.",
        "sources": [
            {"authority": "USDA / National Center for Home Food Preservation", "title": "Complete Guide to Home Canning", "url": "https://nchfp.uga.edu/resources/category/usda-guide", "checked_on": CHECKED_ON},
            {"authority": "U.S. Centers for Disease Control and Prevention", "title": "Home-Canned Foods and Botulism Prevention", "url": "https://www.cdc.gov/botulism/prevention/home-canned-foods.html", "checked_on": CHECKED_ON},
            {"authority": "USDA National Institute of Food and Agriculture", "title": "Safely Fermenting Food at Home", "url": "https://www.nifa.usda.gov/sites/default/files/resource/Safely%20Fermenting%20Food%20at%20Home%20508.pdf", "checked_on": CHECKED_ON},
            {"authority": "U.S. Food and Drug Administration", "title": "Canning Tips", "url": "https://www.fda.gov/media/107843/download", "checked_on": CHECKED_ON},
        ],
    },
    "elder_tech": {
        "id": "elder_tech",
        "title": "Tech help, passwords, and scams",
        "why": "Scammers use calls, texts, emails, and fake websites to steal money, passwords, and personal information. A kind, urgent, or official-sounding voice does not make a request real.",
        "recognize": [
            "Someone asks for your password or a one-time code by call, text, or email",
            "Someone asks for payment by gift card, wire, or crypto, or says to keep it secret",
            "An unexpected message says your account is locked or you must act right now",
        ],
        "safe_procedure": [
            "Hang up or close the message. Do not tap links or open attachments in unexpected messages.",
            "Never share your password or a one-time code with anyone who contacts you first.",
            "Contact the company using a website or phone number you already know, not one from the message.",
            "Use a long, unique password and turn on two-step sign-in where it is offered. Ask a person you trust if you are unsure.",
        ],
        "stop_line": "STOP AND GET HELP: if you sent money or a password, call your bank and a person you trust now. Never share a password or one-time code with anyone who contacts you first.",
        "sources": [
            {"authority": "U.S. Federal Trade Commission", "title": "How to Recognize and Avoid Phishing Scams", "url": "https://consumer.ftc.gov/articles/how-recognize-and-avoid-phishing-scams", "checked_on": CHECKED_ON},
            {"authority": "U.S. Federal Trade Commission", "title": "Protect Your Personal Information From Hackers and Scammers", "url": "https://consumer.ftc.gov/articles/protect-your-personal-information-hackers-and-scammers", "checked_on": CHECKED_ON},
            {"authority": "U.S. Cybersecurity and Infrastructure Security Agency", "title": "4 Things You Can Do To Keep Yourself Cyber Safe", "url": "https://www.cisa.gov/news-events/news/4-things-you-can-do-keep-yourself-cyber-safe", "checked_on": CHECKED_ON},
        ],
    },
    "rig_watch": {
        "id": "rig_watch",
        "title": "Rig cameras, lights, and alerts",
        "why": "A camera or automatic light can invade a neighbor's privacy or break local recording and data rules. Poorly secured cameras can also be watched by strangers, and an automatic track or light can escalate a situation.",
        "recognize": [
            "A camera view includes a neighbor's home, garden, or a public road",
            "The plan records faces, audio, or plate numbers, or tracks someone outside your own boundary",
            "You have not checked current local camera, privacy, light-nuisance, and recording rules",
        ],
        "safe_procedure": [
            "Point cameras at your own property only. Use a geofence and keep tracking inside it.",
            "Do not record faces, audio, or plate numbers. Ask for two-camera confirmation before a light, alert, or track action.",
            "Keep camera feeds local and secured. Share alerts and counts only, never feeds.",
            "Check current local privacy, camera, light, and recording rules, write down the date you checked, and ask a qualified local advisor when unsure.",
        ],
        "stop_line": "STOP AND GET HELP: do not confront anyone, record faces or audio, or track outside your own boundary. If someone is in danger or a crime is happening now, call your local emergency number. This is not legal advice; check current local rules before you turn on cameras, lights, or tracking.",
        "sources": [
            {
                "authority": "U.S. Federal Trade Commission",
                "title": "How To Secure Your Home Security Cameras",
                "url": "https://consumer.ftc.gov/articles/how-secure-your-home-security-cameras",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "UK Government / Information Commissioner's Office",
                "title": "Guidance on the use of domestic CCTV",
                "url": "https://www.gov.uk/government/publications/guidance-on-the-use-of-domestic-cctv/domestic-cctv-using-cctv-systems-on-your-property",
                "checked_on": CHECKED_ON,
            },
        ],
    },
    "legacy": {
        "id": "legacy",
        "title": "Estate and data handover",
        "why": "If instructions are not written down and stored safely, trusted people may not find data, passwords, or wishes in time. Handing over a device can also expose private data.",
        "recognize": [
            "A plan is stored in only one place or only one person knows it exists",
            "The plan includes passwords or unencrypted private notes",
            "Nobody has tested the backup or restore steps",
        ],
        "safe_procedure": [
            "Tell one or two trusted people where the plan and backup are, and what they are allowed to do.",
            "Keep the plan in a local private file and an encrypted backup kept separately.",
            "Before handing over a device, copy what you need, then follow a data sanitization guide for the rest.",
            "Review the plan when people, keys, or devices change.",
        ],
        "stop_line": "STOP AND GET HELP: this is not a will, advance directive, or medical order. Have a qualified local professional check legal and medical wishes, and tell trusted people where the plan is kept. In an emergency, call your local emergency number.",
        "sources": [
            {
                "authority": "NIST",
                "title": "SP 800-88 Rev. 2, Guidelines for Media Sanitization",
                "url": "https://csrc.nist.gov/pubs/sp/800/88/r2/final",
                "checked_on": CHECKED_ON,
            },
            {
                "authority": "Ready.gov",
                "title": "Make A Plan: emergency communications",
                "url": "https://www.ready.gov/plan",
                "checked_on": CHECKED_ON,
            },
        ],
    },
}

CARD_ALIASES = {
    "fuel": "propane",
    "co": "carbon_monoxide",
    "roof": "falls",
    "water": "rainwater",
    "watch": "community_watch",
    "usb": "boot_usb",
    "blackout": "radio",
    "maintenance": "electrical",
    "mentor": "mentoring",
    "apprentice": "mentoring",
    "solar": "solar_cooking",
    "food": "solar_cooking",
    "vehicle": "vehicle_dwelling",
    "dwelling": "vehicle_dwelling",
    "fire": "fire_evacuation",
    "evac": "fire_evacuation",
    "water_law": "water_rules",
    "water_rights": "water_rules",
    "fcc": "radio_station",
    "panel": "solar_panel",
    "pv": "solar_panel",
    "pest": "pest_response",
    "bugs": "pest_response",
    "canning": "preservation",
    "ferment": "preservation",
    "preserving": "preservation",
    "scam": "elder_tech",
    "scams": "elder_tech",
    "password": "elder_tech",
    "tech_help": "elder_tech",
    "machine": "machinery",
    "camera": "rig_watch",
    "watcher": "rig_watch",
    "surveillance": "rig_watch",
}


def card_ids() -> List[str]:
    return sorted(SAFETY_CARDS)


def get_card(card_id: Any) -> Dict[str, Any]:
    key = str(card_id or "").strip().lower()
    key = CARD_ALIASES.get(key, key)
    if key not in SAFETY_CARDS:
        raise ValueError(f"unknown safety card {card_id!r}; choose one of: {', '.join(card_ids())}")
    return SAFETY_CARDS[key]


def format_card(card: Mapping[str, Any]) -> List[str]:
    lines = [
        f"Safety: {card['title']}",
        f"  Why it matters: {card['why']}",
        "  Signs to recognize:",
    ]
    for item in card["recognize"]:
        lines.append(f"    - {item}")
    lines.append("  Safe steps:")
    for step in card["safe_procedure"]:
        lines.append(f"    - {step}")
    lines.append(f"  {card['stop_line']}")
    lines.append("  Sources (checked %s by OffGrid; pages are not fetched at runtime):" % CHECKED_ON)
    for source in card["sources"]:
        lines.append(f"    - {source['authority']}: {source['title']} - {source['url']}")
    return lines
