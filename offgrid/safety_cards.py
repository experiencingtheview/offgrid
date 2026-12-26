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
    "dust_storm": {
        "id": "dust_storm",
        "title": "Dust storms and blowing dust",
        "why": "Dust storms can cut visibility to near zero in minutes and cause chain crashes on roads. Fine dust also causes breathing problems, and blowing dust can carry germs such as Valley Fever spores in some dry areas.",
        "recognize": [
            "A wall of blowing dust on the horizon, or visibility falling fast",
            "Official dust storm warning, blowing dust advisory, or strong wind after dry weather",
            "Coughing, wheezing, eye irritation, or trouble breathing during dusty work or travel",
        ],
        "safe_procedure": [
            "Go indoors and close doors and windows. Bring pets inside and seal gaps in one room with damp towels.",
            "Do not drive into blowing dust. If caught on a road, pull off the pavement as far as you can, stop, turn off all lights, set the parking brake, and keep your foot off the brake.",
            "Stay buckled inside the vehicle until visibility clears. Never stop on the traveled lane.",
            "Use a NIOSH-approved N95 respirator that fits if you must go outside. A cloth does not stop fine dust. Follow official weather alerts and local officials.",
        ],
        "stop_line": "STOP AND GET HELP: do not drive into a dust storm and do not stand outside in dense dust. If you have chest pain, severe trouble breathing, or are in a crash or trapped vehicle, call your local emergency number. This is not an official weather warning.",
        "sources": [
            {"authority": "U.S. National Weather Service", "title": "Dust Storms and Haboobs", "url": "https://www.weather.gov/safety/wind-dust-storm", "checked_on": CHECKED_ON},
            {"authority": "U.S. Centers for Disease Control and Prevention", "title": "Protect Your Respiratory Health During Disaster Cleanup", "url": "https://www.cdc.gov/natural-disasters/safety/what-you-can-do-to-protect-your-respiratory-health-during-disaster-cleanup.html", "checked_on": CHECKED_ON},
        ],
    },
    "elder_fall": {
        "id": "elder_fall",
        "title": "Fall watch, consent, and privacy",
        "why": "Older adults can be badly hurt by a fall, especially if they lie on the floor for a long time. A camera in a bedroom or bathroom breaks privacy and trust, and an automatic alert can be missed or ignored.",
        "recognize": [
            "A fall, a call for help, or a missed check-in with no answer",
            "Head injury signs after a fall: headache, confusion, sleepiness, vomiting, or weakness",
            "A camera, microphone, or other recorder pointed at a bed, bathroom, or dressing area",
        ],
        "safe_procedure": [
            "Get explicit consent from the person, explain what is watched, and use only non-camera sensors and check-ins. Revoke at any time.",
            "Never put cameras, video, audio, or microphones in Elder Fall Watch, and never in private spaces.",
            "After a fall, do not move the person quickly if they are hurt or may have a head, neck, back, or hip injury, unless there is immediate danger. Call your local emergency number if they are hurt, confused, or not responding.",
            "Check on a missed check-in safely now. Do not assume the person is fine. Keep a fall response plan and call a trusted contact or emergency number when needed.",
        ],
        "stop_line": "STOP AND GET HELP: call your local emergency number now for a fall with injury, head injury, confusion, or no response. Never use cameras, video, audio, or microphones in Elder Fall Watch or any private space. This is not medical advice.",
        "sources": [
            {"authority": "U.S. Centers for Disease Control and Prevention", "title": "About Older Adult Fall Prevention", "url": "https://www.cdc.gov/falls/about/index.html", "checked_on": CHECKED_ON},
            {"authority": "U.S. Centers for Disease Control and Prevention", "title": "Preventing Falls and Hip Fractures", "url": "https://www.cdc.gov/falls/prevention", "checked_on": CHECKED_ON},
            {"authority": "U.S. National Institute on Aging", "title": "Six Tips To Help Prevent Falls", "url": "https://www.nia.nih.gov/health/falls-and-falls-prevention/six-tips-help-prevent-falls", "checked_on": CHECKED_ON},
        ],
    },
    "workshop_air": {
        "id": "workshop_air",
        "title": "Workshop dust, fume, and solvent safety",
        "why": "Wood dust, metal dust, welding fume, paint mist, and solvent vapor can harm lungs, cause headaches, and catch fire or explode. A loose dust mask does not stop fumes, and mixing cleaners like bleach and ammonia makes toxic gas.",
        "recognize": [
            "Visible dust hanging in the air, a fume cloud, or a strong solvent smell",
            "Dizziness, headache, coughing, eye burning, or nausea during or after work",
            "No exhaust at the tool, a closed shop or tank, or a dust mask used for solvent or welding fume",
        ],
        "safe_procedure": [
            "Use local exhaust at the source first, vent exhaust away from openings and people, and open the space when you can. Move outdoors for welding, spraying, and solvent work when possible.",
            "Never weld, spray, or use solvent inside a tank, drum, or closed space without trained help and ventilation. Keep flames, sparks, and smoking away.",
            "Wear a fitted NIOSH-approved N95 for fine dust, or the correct cartridge respirator for solvent or welding fume. A dust mask does not stop fumes.",
            "Never mix cleaners. Clean dust with wet methods or a HEPA vacuum, not dry sweeping. Store solvents sealed and away from heat.",
        ],
        "stop_line": "STOP AND GET HELP: stop work and go to fresh air for dizziness, headache, chest tightness, or trouble breathing. Do not mix cleaners. Call your local emergency number for fume exposure, fire, or someone who is confused or hard to wake. This is not a certified exposure check.",
        "sources": [
            {"authority": "U.S. Occupational Safety and Health Administration", "title": "Wood Dust", "url": "https://www.osha.gov/wood-dust", "checked_on": CHECKED_ON},
            {"authority": "U.S. Occupational Safety and Health Administration", "title": "Controlling Hazardous Fume and Gases during Welding", "url": "https://www.osha.gov/sites/default/files/publications/OSHA_FS-3647_WELDING.pdf", "checked_on": CHECKED_ON},
            {"authority": "U.S. Centers for Disease Control and Prevention (NIOSH)", "title": "Control of Wood Dust From Table Saws", "url": "https://www.cdc.gov/niosh/docs/hazardcontrol/hc10.html", "checked_on": CHECKED_ON},
        ],
    },
    "vehicle_recovery": {
        "id": "vehicle_recovery",
        "title": "Vehicle recovery, winching, and jacking",
        "why": "A strap, shackle, or winch cable under tension can snap back with deadly force. A vehicle can fall off a jack, and a tow ball or tie-down point can break off like a projectile. Moving or rising water can sweep a vehicle away.",
        "recognize": [
            "A plan to attach a strap, cable, or winch to a tow ball, tie-down, bumper bracket, or other unrated point",
            "Someone standing in line with a strap or cable, no dampener on the line, or damaged gear",
            "Any part of a person under a vehicle held only by a jack, or a wheel change on a slope or soft ground",
            "Water moving across a road, or water rising around a vehicle",
        ],
        "safe_procedure": [
            "Use only rated recovery points and rated straps, shackles, and winch lines in good condition. Never use a stretch strap as a winch line, and never join straps with a steel shackle.",
            "Use the vehicle jack only to lift. Put rated jack stands on firm, level ground and chock the wheels before any part of a person goes under. Never go under a vehicle supported only by a jack.",
            "Clear everyone from the recovery area, agree on signals, keep people out of the line, and put a dampener on a winch line. Expect a stuck vehicle to need two to three times its normal weight in pull force.",
            "Never enter moving or rising water. Get out, move to higher ground, and call your local emergency number if trapped or in danger. Follow the vehicle manual and ask a qualified person when unsure.",
        ],
        "stop_line": "STOP AND GET HELP: never go under a vehicle held only by a jack, never stand in line with a strap or winch cable, and never enter moving or rising water. Call your local emergency number for a trapped vehicle or injury. This tool gives no recovery rating for your gear.",
        "sources": [
            {"authority": "SafeWork NSW (New South Wales Government)", "title": "Safe recovery of bogged vehicles and equipment", "url": "https://www.safework.nsw.gov.au/your-industry/agriculture,-forestry-and-fishing/farming/safe-recovery-of-bogged-vehicles", "checked_on": CHECKED_ON},
            {"authority": "WorkSafe Western Australia", "title": "Health and safety bulletin No. 22: Working under vehicles and mobile plant", "url": "https://www.worksafe.wa.gov.au/system/files/documents/2025-10/HSB_22.pdf", "checked_on": CHECKED_ON},
            {"authority": "ACCC Product Safety (Australian Government)", "title": "Motor vehicle recovery straps guide", "url": "https://www.productsafety.gov.au/consumers/drive-and-ride-safely/motor-vehicle-recovery-straps-guide", "checked_on": CHECKED_ON},
        ],
    },
    "seed_vault": {
        "id": "seed_vault",
        "title": "Seed saving, storage, and sharing",
        "why": "Seed loses life when it is stored warm or damp, and old seed can fail to grow. Treated seed and diseased or invasive seed can harm gardens, other growers, and local plant health when it is shared.",
        "recognize": [
            "Seed stored in a warm, damp, or sunlit place, or a lot with no germination test in the last year",
            "Treated seed, seed from an unknown source, or seed with mold, insects, or a bad smell",
            "Sharing seed without checking current local seed-sharing and plant-health rules",
        ],
        "safe_procedure": [
            "Keep seed dry and cool in a sealed, labeled container. Record the lot, crop, source, and storage date.",
            "Test germination before you rely on or share a lot. Expect low viability under 70% and do not share weak lots.",
            "Never share treated seed. Check current local seed-sharing, invasive-species, and plant-health rules and record the date you checked.",
            "Keep unknown or diseased seed out of the shared vault. Ask a local extension office for identification and rules when unsure.",
        ],
        "stop_line": "STOP AND GET HELP: never share treated seed or seed from an unknown or diseased source. This is not legal or plant-health advice. Check current local seed-sharing rules before you share or plant seed.",
        "sources": [
            {"authority": "Food and Agriculture Organization of the United Nations", "title": "Genebank Standards for Plant Genetic Resources for Food and Agriculture", "url": "https://www.fao.org/agriculture/crops/thematic-sitemap/theme/seeds-pgr/gbs/en", "checked_on": CHECKED_ON},
            {"authority": "Food and Agriculture Organization of the United Nations", "title": "Genebank Standards (PDF)", "url": "https://www.fao.org/4/i3704e/i3704e.pdf", "checked_on": CHECKED_ON},
        ],
    },
    "foraging": {
        "id": "foraging",
        "title": "Fishing, foraging, and local rules",
        "why": "Some wild plants and mushrooms are deadly, and look-alikes can fool even careful pickers. Fish and game can carry pollutants, and seasons, limits, and land rules differ by place and can change.",
        "recognize": [
            "You are not certain of the plant, mushroom, or fish identity",
            "You have not checked current local seasons, limits, permits, land rules, or fish advisories",
            "Foraged food near busy roads, sprayed land, old industrial ground, or damaged plants",
        ],
        "safe_procedure": [
            "Never eat a wild plant or fungus unless you are certain of its identity. Ask a local extension office or experienced expert when in doubt.",
            "Check current local fishing, hunting, and foraging rules and fish consumption advisories from official sources before each harvest. Record the source and the date you checked.",
            "Wash foraged food well, avoid busy roads and contaminated or sprayed ground, and cook warm dishes until steaming hot. Keep a piece aside for identification if someone becomes unwell.",
            "Take only what you need, respect closed areas and private land, and keep children supervised around wild food.",
        ],
        "stop_line": "STOP AND GET HELP: never eat a wild plant, mushroom, or fish you cannot identify, and never eat fish or forage from an area with a warning or closure. If someone becomes sick after eating wild food, call your local emergency number or poison service. This is not legal or medical advice.",
        "sources": [
            {"authority": "U.S. Environmental Protection Agency", "title": "Choose Fish and Shellfish Wisely", "url": "https://www.epa.gov/choose-fish-and-shellfish-wisely", "checked_on": CHECKED_ON},
            {"authority": "U.S. Environmental Protection Agency", "title": "How Do I Know if a Fish I Caught is Contaminated?", "url": "https://www.epa.gov/choose-fish-and-shellfish-wisely/how-do-i-know-if-fish-i-caught-contaminated", "checked_on": CHECKED_ON},
            {"authority": "UK Food Standards Agency", "title": "Guidance for safe foraging", "url": "https://www.food.gov.uk/safety-hygiene/guidance-for-safe-foraging", "checked_on": CHECKED_ON},
            {"authority": "UK Government", "title": "Guidance for safe foraging", "url": "https://www.gov.uk/government/publications/guidance-for-safe-foraging/guidance-for-safe-foraging", "checked_on": CHECKED_ON},
        ],
    },
    "annual_audit": {
        "id": "annual_audit",
        "title": "Annual system audit: backups, batteries, sensors, skills, and legacy",
        "why": "A backup you never tested can fail when you need it. Old batteries, smoke and CO alarms, and out-of-date sensors can fail quietly. Skills fade, and a legacy plan that nobody reviewed may not be found in time.",
        "recognize": [
            "A backup that has not been restored or checked in the last year",
            "A battery that is swollen, leaking, or old, or an alarm past its service date",
            "A sensor reading that does not match what you see, or a plan that changed contacts or keys",
        ],
        "safe_procedure": [
            "Once a year, test a backup restore in a safe place and keep a second encrypted copy somewhere separate.",
            "Check batteries for swelling, leaks, and heat, and test smoke and CO alarms. Replace alarms past their service date. Use a qualified person for fixed battery banks and wiring.",
            "Compare sensor readings with your own eyes or a second measure, clean and secure sensor mounts, and practice one emergency drill.",
            "Review the legacy plan with a trusted person, update contacts, keys, and the passphrase location, and re-read the safety cards for your systems.",
        ],
        "stop_line": "STOP AND GET HELP: do not open a mains panel, work on fixed battery wiring, or touch a swollen or leaking battery; ask a qualified person. For a real fire, smoke alarm, or CO alarm, get out, stay out, and call your local emergency number. This audit is a local checklist, not a certified inspection.",
        "sources": [
            {"authority": "Ready.gov", "title": "Make A Plan", "url": "https://www.ready.gov/plan", "checked_on": CHECKED_ON},
            {"authority": "Ready.gov", "title": "Home Fires", "url": "https://www.ready.gov/home-fires", "checked_on": CHECKED_ON},
            {"authority": "U.S. Cybersecurity and Infrastructure Security Agency", "title": "4 Things You Can Do To Keep Yourself Cyber Safe", "url": "https://www.cisa.gov/news-events/news/4-things-you-can-do-keep-yourself-cyber-safe", "checked_on": CHECKED_ON},
        ],
    },
    "user_clone": {
        "id": "user_clone",
        "title": "AI clone of a person, consent, and recordings",
        "why": "A clone can put words in a person's mouth, expose private recordings, or be used to trick family and friends. Voice or video clones also drive real scams, and recordings may need permission from everyone in them.",
        "recognize": [
            "A clone is set up without the person's clear, recorded consent",
            "An answer has no citation to the person's own recordings, or mixes in another person's words",
            "The clone is not clearly labeled as an AI clone, or someone asks it for money, codes, or private details",
        ],
        "safe_procedure": [
            "Ask the person first and record their explicit consent. Any person can revoke at any time, and revoking stops new answers and recordings.",
            "Answer only from that person's saved recordings, quote their exact words, and show a citation for each quote. If nothing matches, say so and do not invent an answer.",
            "Always label every answer as an AI clone, not the real person. Keep recordings local and private, and never upload or share them.",
            "Do not use a clone for money, passwords, consent, medical, legal, or emergency decisions. Call the real person to confirm anything important.",
        ],
        "stop_line": "STOP AND GET HELP: if a clone is used to ask for money, codes, or personal details, hang up or close the app and call the real person on a number you already know. Never set up a clone without the person's consent. This is not legal advice; check current local recording and privacy rules.",
        "sources": [
            {"authority": "U.S. National Institute of Standards and Technology", "title": "AI Risk Management Framework", "url": "https://www.nist.gov/itl/ai-risk-management-framework", "checked_on": CHECKED_ON},
            {"authority": "U.S. Federal Trade Commission", "title": "Scammers use AI voice cloning: hear a sound like a family friend asking for money", "url": "https://consumer.ftc.gov/articles/scammers-use-ai-voice-cloning-hear-sounds-family-friend-ask-money", "checked_on": CHECKED_ON},
        ],
    },
    "drone_delivery": {
        "id": "drone_delivery",
        "title": "Small drone delivery and airspace rules",
        "why": "A dropped or drifting drone can cut people, hit vehicles or power lines, and start fires. Flying over people, beyond visual line of sight, in controlled airspace without authorization, or at night without lights can break FAA rules and local privacy rules.",
        "recognize": [
            "The route flies over people, a road, or a crowd, or you cannot see the drone at all times",
            "Controlled airspace or a temporary flight restriction is nearby, or the rules check is stale",
            "Wind is strong, the package is too heavy or loose, or the battery cannot cover the round trip with reserve",
        ],
        "safe_procedure": [
            "Start with an empty pad-to-pad flight within visual line of sight. Record the real result, and fly a package only after stage one passes.",
            "Check current FAA Part 107 or local drone rules and airspace before every flight. Get FAA authorization for controlled airspace yourself; OffGrid does not request it.",
            "Keep people and animals clear of both pads and the route. Never fly over people or drop a package where people may walk.",
            "Check props, battery, payload latch, and wind limits before takeoff. Keep the drone in sight, and land at once if people or aircraft come near.",
        ],
        "stop_line": "STOP AND GET HELP: do not fly over people, near emergency response, or beyond visual line of sight. If the drone drifts toward people, roads, or power lines, climb or hold clear if you can and land in a safe open place. This is not legal advice or a flight clearance; follow FAA Part 107 and local rules.",
        "sources": [
            {"authority": "U.S. Federal Aviation Administration", "title": "Small Unmanned Aircraft Rule (Part 107)", "url": "https://www.faa.gov/uas/commercial_operators/part_107", "checked_on": CHECKED_ON},
            {"authority": "U.S. Federal Aviation Administration", "title": "Commercial Operators", "url": "https://www.faa.gov/uas/commercial_operators", "checked_on": CHECKED_ON},
        ],
    },
    "rig_spotter": {
        "id": "rig_spotter",
        "title": "Spotter guidance, backing, and low clearances",
        "why": "A large rig has blind spots and wide tail swing. Many backover deaths happen to people standing directly behind a vehicle, and awnings, antennas, and roof gear hit low branches, wires, or canopies.",
        "recognize": [
            "The driver cannot see the spotter, or nobody is spotting",
            "A low branch, wire, canopy, or bridge has less clearance than the rig height plus one foot",
            "The rig is turning near a curb, post, wall, or people on foot",
        ],
        "safe_procedure": [
            "Use a spotter outside the vehicle. Agree on STOP, SLOW, and GO signals before the driver moves, and stop at once on STOP or if the spotter is not visible.",
            "The spotter stays out of the path of travel and never stands directly behind or in front of the vehicle.",
            "The driver stays responsible. Driver-assist cameras and sensors do not replace looking and a spotter, and OffGrid never drives the vehicle.",
            "Walk the route first and check clearance against your measured rig height. Do not enter if the margin is under one foot.",
        ],
        "stop_line": "STOP AND GET HELP: stop at once if you lose sight of the spotter, hear STOP, or hear or feel contact. For a low clearance, do not enter; use another route or ask the site staff. This guidance replaces no driver training and makes no autonomous driving claim.",
        "sources": [
            {"authority": "U.S. National Highway Traffic Safety Administration", "title": "Driver Assistance Technologies", "url": "https://www.nhtsa.gov/equipment/driver-assistance-technologies", "checked_on": CHECKED_ON},
            {"authority": "U.S. National Highway Traffic Safety Administration", "title": "Automated Vehicles Safety", "url": "https://www.nhtsa.gov/technology-innovation/automated-vehicles-safety", "checked_on": CHECKED_ON},
        ],
    },
    "towing": {
        "id": "towing",
        "title": "Trailer towing, payload, and tongue weight",
        "why": "A tow vehicle can lose steering, braking, or stability when it is over its GVWR, GCWR, axle, or tongue ratings, or when tongue weight is too low or too high. Trailer sway and trailer detachment can cause serious crashes.",
        "recognize": [
            "Loaded trailer or tongue weight is over the vehicle, hitch, or trailer rating",
            "Tongue weight is far below 10% or above 15% of loaded trailer weight, or the trailer sits nose-high or nose-low",
            "The trailer sways or fish-tails, or the steering feels light while towing",
        ],
        "safe_procedure": [
            "Use the vehicle door label and owner manual for GVWR, GCWR, GAWR, and tow and tongue ratings. Use the trailer plate for trailer GVWR.",
            "Weigh the loaded vehicle and trailer at a certified scale, including tongue weight, before a long trip.",
            "Load heavy items low and near the trailer axle so tongue weight stays near 10-15% of trailer weight, without exceeding any rating.",
            "Check lights, tires, brakes, safety chains, coupler latch, and mirrors before driving. Slow down and pull over safely if sway starts.",
        ],
        "stop_line": "STOP AND GET HELP: do not tow if any rating is exceeded, tongue weight is outside a stable range, or the trailer sways or detaches. Stop in a safe place and ask a qualified towing specialist or mechanic for help.",
        "sources": [
            {"authority": "GOV.UK", "title": "Tow a trailer or caravan with a car: safety checks", "url": "https://www.gov.uk/guidance/tow-a-trailer-with-a-car-safety-checks", "checked_on": "2026-12-23"},
            {"authority": "Texas Department of Insurance", "title": "Light-Duty Trailer Safety Fact Sheet", "url": "https://www.tdi.texas.gov/pubs/videoresource/fstrailerld.pdf", "checked_on": "2026-12-23"},
            {"authority": "U.S. Federal Motor Carrier Safety Administration", "title": "Cargo Securement Rules", "url": "https://www.fmcsa.dot.gov/regulations/cargo-securement/cargo-securement-rules", "checked_on": "2026-12-23"},
        ],
    },
    "shutoffs": {
        "id": "shutoffs",
        "title": "Home utility shutoffs (gas, electric, water)",
        "why": "Knowing where and how to shut off utilities can prevent gas explosions, fires, flooding, and electrocution during an emergency. Gas is especially dangerous because a spark can ignite a leak.",
        "recognize": [
            "Rotten-egg or sulfur smell, hissing or blowing sound, or a damaged gas line or meter",
            "Water spraying or flooding near electrical outlets or a breaker panel",
            "Burning smell, smoke from the panel, sparking, or a breaker that will not stay reset",
        ],
        "safe_procedure": [
            "For a gas smell or hissing: get everyone out first. Do not touch electrical switches, light matches, or use a phone inside. Call your gas utility or local emergency number from a safe place.",
            "Only shut off the gas meter valve if you can do it safely from outside and you have learned the utility's procedure. Never turn the gas back on yourself; only a qualified professional may restore it.",
            "For water: shut the main valve only if it is dry and safe to reach. For electricity: if it is dry and safe, turn off individual circuits before the main breaker; never wade through water to reach a panel.",
            "Label each valve and breaker, keep a suitable wrench near the gas meter, and practice the steps without actually turning off the gas.",
        ],
        "stop_line": "STOP AND GET HELP: for a gas smell, fire, sparking panel, or water near electrical equipment, leave the area and call your local emergency number or utility from a safe place. Do not repair or restore utility service yourself.",
        "sources": [
            {"authority": "Ready.gov (FEMA)", "title": "Safety Skills: utility shutoffs", "url": "https://www.ready.gov/safety-skills", "checked_on": "2026-12-23"},
            {"authority": "Washington State Department of Health", "title": "Turning Off the Utilities", "url": "https://doh.wa.gov/emergencies/be-prepared-be-safe/severe-weather-and-natural-disasters/turning-utilities", "checked_on": "2026-12-23"},
        ],
    },
    "family_plan": {
        "id": "family_plan",
        "title": "Household emergency communication and reunification",
        "why": "Families may be apart when an emergency strikes. Without an agreed out-of-area contact, meeting places, and check-in plan, people may not know where to go or how to tell others they are safe.",
        "recognize": [
            "No shared out-of-area contact or written meeting places",
            "No one knows how to check in when phone lines are busy",
            "Children or caregivers do not know where to go or who to call",
        ],
        "safe_procedure": [
            "Pick one out-of-area contact everyone can call or text if local lines are busy. Text first; talk only if needed.",
            "Agree on a familiar meeting place near home and another outside the neighborhood. Practice getting there.",
            "Write a paper copy of contacts and the plan for each person and keep it in a wallet, backpack, or emergency kit.",
            "Call your local emergency number for danger or injury. Follow official local evacuation and shelter instructions.",
        ],
        "stop_line": "STOP AND GET HELP: if anyone is in danger, hurt, or missing in an emergency, call your local emergency number. OffGrid does not send messages or track people.",
        "sources": [
            {"authority": "Ready.gov (FEMA)", "title": "Make a Plan", "url": "https://www.ready.gov/plan", "checked_on": "2026-12-23"},
            {"authority": "Ready.gov (FEMA)", "title": "Make a Plan for Kids", "url": "https://www.ready.gov/kids/make-a-plan", "checked_on": "2026-12-23"},
        ],
    },
    "wood_heat": {
        "id": "wood_heat",
        "title": "Wood stoves, fireplaces, and chimney safety",
        "why": "Wood smoke and creosote build up in chimneys and can start a chimney fire. Poor clearances, damaged flues, wet wood, or a closed damper can also cause house fires and carbon monoxide poisoning.",
        "recognize": [
            "Creosote, soot, or smoke inside the flue or chimney, or a strong smoky smell indoors",
            "Soot around the stove door, cracked or damaged connector, or missing bricks or mortar",
            "Damp wood that hisses or does not ignite easily; a glowing or smoldering fire with little heat",
            "Headache, dizziness, or nausea in the home while a wood appliance is burning",
        ],
        "safe_procedure": [
            "Have a qualified chimney professional inspect and sweep the chimney at least once a year, before heating season.",
            "Keep the appliance clearances required by the manufacturer. Keep wood, paper, and fuel away from the stove and connector.",
            "Burn only dry, seasoned wood at or below 20% moisture. Never burn garbage, treated or painted wood, or driftwood.",
            "Install and test smoke and carbon monoxide alarms. Leave the damper open until the fire is out and ashes are cold.",
            "Put ashes in a metal can with a metal lid, outside on bare ground away from buildings and fuel.",
        ],
        "stop_line": "STOP AND GET HELP: if a chimney fire starts, a CO alarm sounds, or anyone has headache, dizziness, or confusion, get everyone outside to fresh air and call your local emergency number. Do not use water on a chimney fire or re-enter until emergency staff say it is safe.",
        "sources": [
            {"authority": "U.S. Environmental Protection Agency", "title": "Best Wood-Burning Practices (Burn Wise)", "url": "https://www.epa.gov/burnwise/best-wood-burning-practices", "checked_on": "2026-12-23"},
            {"authority": "U.S. Consumer Product Safety Commission", "title": "Home Heating Equipment", "url": "https://www.cpsc.gov/Safety-Education/Safety-Education-Centers/Carbon-Monoxide-Information-Center/Home-Heating-Equipment", "checked_on": "2026-12-23"},
            {"authority": "Oregon State Fire Marshal", "title": "Home Heating: Wood and Pellet Heating", "url": "https://www.oregon.gov/osfm/education/Pages/home-heating.aspx", "checked_on": "2026-12-23"},
        ],
    },
    "pantry": {
        "id": "pantry",
        "title": "Deep pantry food and water rotation",
        "why": "Stored food can spoil or lose nutrition, and stored water can become unsafe. Without dates and rotation, supplies may be past their best-by date or too little when needed.",
        "recognize": [
            "Cans that are bulging, leaking, rusted through, or deeply dented; packages with holes or pests",
            "Powdery, musty, or unusual smells; mold in dry goods; damp or warm storage",
            "Food or water past its best-by date, or water containers that held chemicals or cannot be sealed",
            "Stored water less than 1 gallon per person and pet per day",
        ],
        "safe_procedure": [
            "Store shelf-stable food in a cool, dry, dark place away from fuel, paint, and chemicals; protect it from pests and floodwater.",
            "Label items with the date stored and best-by date. Put new items at the back and use the oldest first.",
            "Keep at least a 3-day water supply, ideally 14 days, at 1 gallon per person and pet per day; store more for heat, illness, or pregnancy.",
            "Use commercially bottled water or food-grade containers. If you store tap water, follow local health guidance and replace it regularly.",
            "Check cans and packages before use. When in doubt, throw it out; do not eat food from damaged, leaking, or bulging containers.",
        ],
        "stop_line": "STOP AND GET HELP: do not drink water of unknown quality or eat food from damaged, leaking, bulging, or foul-smelling containers. During a water emergency, follow local boil-water or health notices and official disinfection steps.",
        "sources": [
            {"authority": "FoodSafety.gov (USDA/FDA/CDC)", "title": "Food Safety in a Disaster or Emergency", "url": "https://www.foodsafety.gov/keep-food-safe/food-safety-in-disaster-or-emergency", "checked_on": "2026-12-23"},
            {"authority": "USDA Food Safety and Inspection Service", "title": "Shelf-Stable Food Safety", "url": "https://www.fsis.usda.gov/food-safety/safe-food-handling-and-preparation/food-safety-basics/shelf-stable-food", "checked_on": "2026-12-23"},
            {"authority": "Ready.gov (FEMA)", "title": "Food", "url": "https://www.ready.gov/food", "checked_on": "2026-12-23"},
            {"authority": "U.S. Centers for Disease Control and Prevention", "title": "How to Create and Store an Emergency Water Supply", "url": "https://www.cdc.gov/water-emergency/about/how-to-create-and-store-an-emergency-water-supply.html", "checked_on": "2026-12-23"},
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
    "dust": "dust_storm",
    "duststorm": "dust_storm",
    "fall_watch": "elder_fall",
    "elder_fall": "elder_fall",
    "fall_alert": "elder_fall",
    "wood_dust": "workshop_air",
    "fumes": "workshop_air",
    "ventilation": "workshop_air",
    "recovery": "vehicle_recovery",
    "winch": "vehicle_recovery",
    "jacking": "vehicle_recovery",
    "seed": "seed_vault",
    "seeds": "seed_vault",
    "fish": "foraging",
    "forage": "foraging",
    "audit": "annual_audit",
    "yearly": "annual_audit",
    "clone": "user_clone",
    "user_clone": "user_clone",
    "ai_clone": "user_clone",
    "drone": "drone_delivery",
    "drone_delivery": "drone_delivery",
    "spotter": "rig_spotter",
    "rig_spotter": "rig_spotter",
    "backing": "rig_spotter",
    "tow": "towing",
    "trailer": "towing",
    "shutoff": "shutoffs",
    "utilities": "shutoffs",
    "family": "family_plan",
    "reunification": "family_plan",
    "wood": "wood_heat",
    "chimney": "wood_heat",
    "wood_stove": "wood_heat",
    "food_store": "pantry",
    "deep_pantry": "pantry",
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
    dates = sorted({str(source.get("checked_on") or CHECKED_ON) for source in card["sources"]})
    lines.append("  Sources (checked %s by OffGrid; pages are not fetched at runtime):" % ", ".join(dates))
    for source in card["sources"]:
        lines.append(f"    - {source['authority']}: {source['title']} - {source['url']}")
    return lines
