"""Shared official sources for the round-five Field tools.

Every safety claim in the round-five tools names an official publisher, a
title, a URL and the plain claim it supports.  The hazard sources from
``field_recycling`` are reused here so there is one provenance shape across the
parts library, repair companion, weather station, greenhouse, workshop spotter,
livestock guard, camp planner and medical vault.

Rules:

* URLs point at the official publisher.  OffGrid does not invent a source, a
  numeric limit or a local rule.
* ``supports`` says only what the source actually says.  A tool must not turn a
  general warning into a made-up threshold.
* Text in these tools is general guidance, not medical, veterinary, legal or
  engineering advice.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

from .field_recycling import SOURCES as _HAZARD_SOURCES
from .field_recycling import source_record as _hazard_source_record

# Official publishers used by the round-five field tools.  Tests check that
# every URL uses one of these hosts.
OFFICIAL_HOSTS = (
    "epa.gov",
    "osha.gov",
    "cdc.gov",
    "nrc.gov",
    "cpsc.gov",
    "weather.gov",
    "noaa.gov",
    "ready.gov",
    "usda.gov",
    "ams.usda.gov",
    "samhsa.gov",
    "988lifeline.org",
    "extension.illinois.edu",
    "extension.missouri.edu",
    "yardandgarden.extension.iastate.edu",
    "ask.ifas.ufl.edu",
    "archive.cdc.gov",
    "redcross.org",
    "heart.org",
    "medlineplus.gov",
    "nhlbi.nih.gov",
    "poisonhelp.hrsa.gov",
    "nasa.gov",
    "nps.gov",
    "nhtsa.gov",
    "phmsa.dot.gov",
    "bar.ca.gov",
    "usfa.fema.gov",
    "fda.gov",
    "usgs.gov",
    "cisa.gov",
    "ftc.gov",
    "faa.gov",
    "ecfr.gov",
    "fcc.gov",
    "nist.gov",
    "fmcsa.dot.gov",
    "airnow.gov",
    "nccih.nih.gov",
)

FIELD_SOURCES: Dict[str, Dict[str, str]] = {
    "osha-1910-133": {
        "publisher": "Occupational Safety and Health Administration (OSHA)",
        "title": "1910.133 Eye and face protection",
        "url": "https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.133",
        "supports": (
            "Eye or face protection is required when a person is exposed to "
            "flying particles, molten metal, liquid chemicals, acids, caustic "
            "liquids, chemical gases or vapors, or potentially injurious light; "
            "eye protection must give side protection when flying objects are "
            "a hazard."
        ),
    },
    "osha-1910-212": {
        "publisher": "Occupational Safety and Health Administration (OSHA)",
        "title": "1910.212 General requirements for all machines",
        "url": "https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.212",
        "supports": (
            "Machine guarding protects the operator and others from hazards "
            "such as point of operation, ingoing nip points, rotating parts, "
            "flying chips and sparks; guards must be attached to the machine "
            "where possible and must not create a hazard themselves."
        ),
    },
    "osha-1910-106": {
        "publisher": "Occupational Safety and Health Administration (OSHA)",
        "title": "1910.106 Flammable liquids",
        "url": "https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.106",
        "supports": (
            "Flammable liquids must be handled, stored and used with controls "
            "for their fire and explosion hazards; keep them away from ignition "
            "sources and use closed containers and ventilation."
        ),
    },
    "nws-heat": {
        "publisher": "National Weather Service (NWS)",
        "title": "Heat Safety Tips and Resources",
        "url": "https://www.weather.gov/safety/heat",
        "supports": (
            "Heat can be very taxing on the body and can lead to heat-related "
            "illness or make existing health conditions worse; everyone can be "
            "vulnerable, and some people are more at risk than others."
        ),
    },
    "nws-cold": {
        "publisher": "National Weather Service (NWS)",
        "title": "Cold Weather Safety",
        "url": "https://www.weather.gov/safety/cold",
        "supports": (
            "Extremely cold air can cause frostbite and hypothermia; uncovered "
            "skin and the extremities such as hands and feet are most prone to "
            "frostbite."
        ),
    },
    "nws-cold-during": {
        "publisher": "National Weather Service (NWS)",
        "title": "During Extremely Cold Weather",
        "url": "https://www.weather.gov/safety/cold-during",
        "supports": (
            "For frostbite, get indoors as quickly as possible, do not rub or "
            "massage cold body parts, and use warm, not hot, water for "
            "rewarming; get medical help for severe signs."
        ),
    },
    "nws-wind": {
        "publisher": "National Weather Service (NWS)",
        "title": "Wind Safety",
        "url": "https://www.weather.gov/safety/wind",
        "supports": (
            "High winds can cause damage and downed power lines; when winds "
            "are sustained at 40 to 50 mph isolated wind damage is possible, "
            "and stronger gusts can do more. Stay clear of downed power lines "
            "and report them, and follow NWS watches and warnings."
        ),
    },
    "nws-flood": {
        "publisher": "National Weather Service (NWS)",
        "title": "Turn Around Don't Drown",
        "url": "https://www.weather.gov/safety/flood-turn-around-dont-drown",
        "supports": (
            "Six inches of fast-moving flood water can knock over an adult, "
            "twelve inches can carry away most cars, and two feet can carry "
            "away SUVs and trucks; it is never safe to drive or walk into "
            "flood waters."
        ),
    },
    "nws-arroyo": {
        "publisher": "National Weather Service (NWS)",
        "title": "Flash Floods (Weather Forecast Office Pueblo)",
        "url": "https://www.weather.gov/pbz/floods",
        "supports": (
            "An arroyo is a water-carved gully or normally dry creek bed; "
            "arroyos can fill with fast-moving water very quickly, and flash "
            "flooding at one Arizona arroyo took only 58 seconds to develop. "
            "Never walk, swim or drive through swift water."
        ),
    },
    "cdc-heat-pets": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Heat and Pets",
        "url": "https://www.cdc.gov/heat-health/risk-factors/heat-and-pets.html",
        "supports": (
            "Take steps to protect pets on hot days; pets can suffer from "
            "heat-related illness, and you should never leave a pet in a "
            "parked car."
        ),
    },
    "cdc-water-treatment": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "About Water Treatment Options When Hiking, Camping, or Traveling",
        "url": "https://www.cdc.gov/drinking-water/prevention/water-treatment-hiking-camping-traveling.html",
        "supports": (
            "If you are not sure whether water is safe to drink, treat it to "
            "remove germs; boiling is the best way to kill germs and the next "
            "best option is to filter and then disinfect. Do not drink water "
            "contaminated with harmful chemicals."
        ),
    },
    "cdc-water-storage": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Safe Water Storage",
        "url": "https://www.cdc.gov/global-water-sanitation-hygiene/about/about-safe-water-storage.html",
        "supports": (
            "Safe storage containers prevent contamination of safe water; do "
            "not use containers that previously held toxic chemicals such as "
            "bleach, pesticides or petroleum products."
        ),
    },
    "ready-water": {
        "publisher": "Ready.gov (FEMA)",
        "title": "Build A Kit",
        "url": "https://www.ready.gov/build-a-kit",
        "supports": (
            "A basic emergency supply kit should include water, about one "
            "gallon per person per day for several days, for drinking and "
            "sanitation."
        ),
    },
    "ready-plan": {
        "publisher": "Ready.gov (FEMA)",
        "title": "Make a Plan Form",
        "url": "https://www.ready.gov/plan-form",
        "supports": (
            "A family emergency communication plan should list each person's "
            "contact details and important medical or other information so "
            "people can reconnect and share needs in an emergency."
        ),
    },
    "ready-animals": {
        "publisher": "Ready.gov (FEMA)",
        "title": "Prepare Your Pets for Disasters",
        "url": "https://www.ready.gov/animals",
        "supports": (
            "Pets and large animals such as horses, goats and pigs should be "
            "included in an emergency plan; know who can care for or evacuate "
            "them, keep vaccination records, and contact your local emergency "
            "management office, animal shelter or animal control office for "
            "advice."
        ),
    },
    "usda-seed-testing": {
        "publisher": "U.S. Department of Agriculture (USDA), Agricultural Marketing Service",
        "title": "Seed Testing Program",
        "url": "https://www.ams.usda.gov/services/seed-testing/apply",
        "supports": (
            "Seed testing includes germination tests that report normal, "
            "abnormal, dead and dormant seeds, and viability tests that can "
            "detect dormant seed."
        ),
    },
    "uiuc-seed-germination": {
        "publisher": "University of Illinois Extension",
        "title": "Are my seeds still good? Testing seed germination",
        "url": "https://extension.illinois.edu/blogs/good-growing/2023-01-20-are-my-seeds-still-good-testing-seed-germination",
        "supports": (
            "A simple germination test uses a damp paper towel and a sealed "
            "container with about 10 seeds; if 70 to 90 percent germinate the "
            "seed can still be used but sow a little heavier, and if fewer "
            "than 50 to 60 percent germinate it is probably best to buy new "
            "seeds."
        ),
    },
    "uf-ifas-greenhouse-heating": {
        "publisher": "University of Florida IFAS Extension",
        "title": "Heating Greenhouses",
        "url": "https://ask.ifas.ufl.edu/publication/AE015/pdf",
        "supports": (
            "Unvented or improperly vented gas- or oil-fired heaters produce "
            "carbon monoxide and other gases harmful to humans and plants; "
            "exhaust gases must be vented outside and adequate intake air "
            "must be available for combustion."
        ),
    },
    "epa-pesticides-iaq": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Pesticides' Impact on Indoor Air Quality",
        "url": "https://www.epa.gov/indoor-air-quality-iaq/pesticides-impact-indoor-air-quality",
        "supports": (
            "Use pesticides strictly according to the label directions, mix "
            "or dilute outdoors or in a well-ventilated area, apply only the "
            "recommended amount, increase ventilation, and ventilate the area "
            "well after use."
        ),
    },
    "faa-part-107": {
        "publisher": "Federal Aviation Administration (FAA)",
        "title": "Small Unmanned Aircraft Systems (UAS) Regulations (Part 107)",
        "url": "https://www.faa.gov/newsroom/small-unmanned-aircraft-systems-uas-regulations-part-107",
        "supports": (
            "Anyone flying under Part 107 must register each drone they intend "
            "to operate, put the registration number on the drone and carry "
            "the registration. A person operating the controls under Part 107 "
            "needs a remote pilot certificate with a small UAS rating or must "
            "be under the direct supervision of a person who holds one. Part "
            "107 limits flight to 400 feet above ground level (higher within "
            "400 feet of a structure and not above 400 feet above its top), "
            "100 mph groundspeed, 3 statute miles visibility and cloud "
            "clearance. A drone can carry an external load if it is securely "
            "attached and does not adversely affect flight characteristics "
            "or controllability."
        ),
    },
    "faa-register-drone": {
        "publisher": "Federal Aviation Administration (FAA)",
        "title": "How to Register Your Drone",
        "url": "https://www.faa.gov/uas/getting_started/register_drone",
        "supports": (
            "All drones must be registered, except those that weigh 0.55 "
            "pounds (250 grams) or less and are flown under the Exception for "
            "Limited Recreational Operations. Drones registered under that "
            "recreational exception cannot be flown under Part 107. Drones "
            "that are required to be registered or are registered, including "
            "those flown for recreation, business or public safety, must "
            "comply with Remote ID."
        ),
    },
    "ecfr-part-107-23": {
        "publisher": "Electronic Code of Federal Regulations (eCFR), 14 CFR 107.23",
        "title": "Hazardous operation (14 CFR 107.23)",
        "url": "https://www.ecfr.gov/current/title-14/chapter-I/subchapter-F/part-107/subpart-B/section-107.23",
        "supports": (
            "No person may operate a small unmanned aircraft system in a "
            "careless or reckless manner so as to endanger the life or "
            "property of another, or allow an object to be dropped from a "
            "small unmanned aircraft in a manner that creates an undue hazard "
            "to persons or property."
        ),
    },
}

# Round-seven sources: heat and cold survival, first aid voice coach, emergency
# water, soil amendments, night sky safety, salvage vehicle safety, quiet hours
# alarms and sleep health.  Every URL was checked against the official
# publisher and every claim is kept to what the source says.
ROUND7_SOURCES: Dict[str, Dict[str, str]] = {
    "nws-heat-risk": {
        "publisher": "National Weather Service (NWS)",
        "title": "The Heat Index",
        "url": "https://www.weather.gov/fwd/heat2",
        "supports": (
            "NWS heat index risk table: 80 to 90 F, fatigue possible; 90 to 105 F, "
            "sunstroke, heat cramps or heat exhaustion possible with prolonged "
            "exposure or activity; 105 to 130 F, sunstroke, heat cramps or heat "
            "exhaustion likely and heatstroke possible; 130 F or higher, heat or "
            "sunstroke highly likely with continued exposure. Values are for "
            "shady locations, and full sunshine can raise heat index values by "
            "up to 15 F."
        ),
    },
    "nws-windchill": {
        "publisher": "National Weather Service (NWS)",
        "title": "WindChill",
        "url": "https://www.weather.gov/ama/WindChill",
        "supports": (
            "The NWS wind chill chart includes a frostbite indicator showing "
            "how long exposed skin can be exposed before frostbite develops "
            "(30, 10 and 5 minutes in the shaded areas). Example: 0 F with a "
            "15 mph wind gives a wind chill of -19 F and exposed skin can "
            "freeze in 30 minutes."
        ),
    },
    "nws-hypothermia": {
        "publisher": "National Weather Service (NWS)",
        "title": "Cold Weather Safety: Wind Chill Questions",
        "url": "https://www.weather.gov/safety/cold-faqs",
        "supports": (
            "Hypothermia occurs when body temperature falls below 95 F; warning "
            "signs include uncontrollable shivering, memory loss, "
            "disorientation, incoherence, slurred speech, drowsiness and "
            "exhaustion. Get medical attention immediately; warm the body core "
            "first and slowly. Frostbite signs include loss of feeling and a "
            "white or pale appearance in fingers, toes, ear lobes or nose tip."
        ),
    },
    "medlineplus-first-aid": {
        "publisher": "MedlinePlus (U.S. National Library of Medicine, NIH)",
        "title": "First Aid",
        "url": "https://medlineplus.gov/firstaid.html",
        "supports": (
            "For cuts, rinse with clean water and apply firm steady pressure "
            "with gauze; if blood soaks through, add more gauze on top rather "
            "than removing the first layer. Seek medical care if bleeding does "
            "not stop after 10 minutes of firm pressure, or if the wound is "
            "deep, gaping, or caused by a dirty or rusty object. Back blows and "
            "abdominal thrusts can help a choking person."
        ),
    },
    "medlineplus-cpr": {
        "publisher": "MedlinePlus (U.S. National Library of Medicine, NIH)",
        "title": "CPR",
        "url": "https://medlineplus.gov/cpr.html",
        "supports": (
            "Check response and normal breathing; call 911; place the heel of "
            "one hand on the center of the chest with the other hand on top; "
            "push hard and fast about 2 inches deep at about 100 to 120 pushes "
            "per minute; let the chest fully rise between pushes. Reading about "
            "CPR is not the same as hands-on training; an accredited course is "
            "the best way to be prepared."
        ),
    },
    "redcross-hands-only-cpr": {
        "publisher": "American Red Cross",
        "title": "Hands-Only CPR",
        "url": "https://www.redcross.org/get-help/how-to-prepare-for-emergencies/hands-only-cpr.html",
        "supports": (
            "Hands-only CPR steps for adults: have someone call 911 and get an "
            "AED, place the person on their back on a firm flat surface, place "
            "the heel of one hand in the center of the chest with the other "
            "hand on top, put shoulders over hands, push hard and fast at "
            "least 2 inches at 100 to 120 compressions per minute, and allow "
            "the chest to return to its normal position after each compression."
        ),
    },
    "aha-choking": {
        "publisher": "American Heart Association (AHA)",
        "title": "What to do if someone is choking and when to start CPR",
        "url": "https://www.heart.org/en/news/2026/01/20/cpr-and-knowing-how-to-help-someone-choking-could-prevent-a-heart-crisis",
        "supports": (
            "Call 911 immediately. For conscious adults and children, alternate "
            "five back blows followed by five abdominal thrusts until the "
            "object is expelled or the person becomes unresponsive; start CPR "
            "if the person becomes unresponsive. For infants, alternate five "
            "back blows and five chest thrusts using the heel of one hand; "
            "abdominal thrusts are not recommended for infants."
        ),
    },
    "poisonhelp": {
        "publisher": "Poison Help (HRSA)",
        "title": "What You Can Do",
        "url": "https://poisonhelp.hrsa.gov/what-you-can-do",
        "supports": (
            "If the person is not breathing, call 911. If the person inhaled "
            "poison, get them fresh air right away. If poison is on the skin, "
            "take off any clothing the poison touched and rinse skin with "
            "running water for 15 to 20 minutes. If poison is in the eyes, "
            "rinse eyes with running water for 15 to 20 minutes. Do not use "
            "activated charcoal when you think someone may have been poisoned; "
            "call Poison Help and follow their instructions."
        ),
    },
    "cdc-seizure-first-aid": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "First Aid for Seizures",
        "url": "https://www.cdc.gov/epilepsy/first-aid-for-seizures",
        "supports": (
            "Keep calm and stay with the person; remove nearby objects that "
            "can cause injury; turn the person gently on their side if they "
            "are lying down; time the seizure and if it lasts more than 5 "
            "minutes, seek immediate medical attention or call 911; after the "
            "seizure ends, help the person sit in a safe place to recover."
        ),
    },
    "cdc-water-safe": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "How to Make Water Safe in an Emergency",
        "url": "https://www.cdc.gov/healthywater/emergency/making-water-safe.html",
        "supports": (
            "Boiling is the best way to kill germs. If water is cloudy, first "
            "filter it through a clean cloth, paper towel or coffee filter, or "
            "let it settle. Bring clear water to a rolling boil for 1 minute; "
            "at elevations above 6,500 feet boil for 3 minutes. Chemical "
            "disinfectants do not work as well as boiling for some parasites "
            "such as Cryptosporidium and Giardia; follow the product label."
        ),
    },
    "cdc-water-advisory": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Drinking Water Advisories: An Overview",
        "url": "https://www.cdc.gov/water-emergency/about/drinking-water-advisories-an-overview.html",
        "supports": (
            "A boil water advisory tells you to use bottled water or boil "
            "tap water before using it. Bring water to a full rolling boil "
            "for 1 minute; at elevations above 6,500 feet boil for 3 minutes, "
            "and allow boiled water to cool before use. A do-not-drink "
            "advisory tells you to use commercially bottled water."
        ),
    },
    "cdc-water-boil-limit": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Household Water Treatment",
        "url": "https://www.cdc.gov/global-water-sanitation-hygiene/about/about-household-water-treatment.html",
        "supports": (
            "Bring clear water to a rolling boil for 1 minute; at elevations "
            "above 6,500 feet boil for 3 minutes. If the water has a harmful "
            "chemical or radioactive material in it, boiling will not make it "
            "drinkable."
        ),
    },
    "epa-lead-gardening": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Healthy Gardening Practices to Reduce Exposure to Lead-Contaminated Soil",
        "url": "https://www.epa.gov/lead/healthy-gardening-practices-reduce-exposure-lead-contaminated-soil",
        "supports": (
            "Use raised beds filled with clean soil; wear gloves; wash hands, "
            "toys, tools and clothes after gardening; keep children and pets "
            "out of the garden if lead levels are unknown; store garden tools "
            "outside living areas; take shoes off at the door; locate gardens "
            "away from old painted buildings and heavily trafficked roads; "
            "test soil for lead through a qualified laboratory."
        ),
    },
    "epa-lead-soil": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Lead in Soil",
        "url": "https://www.epa.gov/lead/lead-soil",
        "supports": (
            "People can be exposed to lead in soil by ingesting soil or by "
            "touching soil and then touching the mouth or face, and by eating "
            "fruits and vegetables grown in contaminated soil. Soil can be "
            "tested for lead, best by a qualified laboratory; wash hands and "
            "exposed skin with clean water after contact with soil."
        ),
    },
    "epa-lead-soil-pdf": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Lead in Soil",
        "url": "https://www.epa.gov/sites/default/files/2020-10/documents/lead-in-soil-aug2020.pdf",
        "supports": (
            "EPA defines a soil lead hazard as bare soil on residential real "
            "property or a child-occupied facility that contains total lead "
            "equal to or exceeding 400 parts per million (ppm) in a play "
            "area, or an average of 1,200 ppm of bare soil in the rest of the "
            "yard based on soil samples; states may have their own values. "
            "Recommendations include covering soil with clean soil, "
            "vegetation or mulch, washing hands after contact, and washing "
            "produce and peeling root crops."
        ),
    },
    "iastate-wood-ash": {
        "publisher": "Iowa State University Extension",
        "title": "Using Wood Ashes in the Home Garden",
        "url": "https://yardandgarden.extension.iastate.edu/how-to/using-wood-ashes-home-garden",
        "supports": (
            "Wood ash raises soil pH and can substitute for lime, but it can "
            "raise pH too high and changes pH more quickly than lime. Do not "
            "apply it around acid-loving plants such as azaleas, rhododendrons "
            "and blueberries. Wood ash can contain trace levels of heavy "
            "metals like lead; conduct a soil test if concerned."
        ),
    },
    "missouri-wood-ash": {
        "publisher": "University of Missouri Extension",
        "title": "Don't trash the ashes",
        "url": "https://extension.missouri.edu/news/dont-trash-the-ashes",
        "supports": (
            "The ideal pH range for most garden plants is about 6.0 to 6.5. "
            "Wood ashes are highly alkaline; as a safety precaution wear "
            "protective glasses. Excessive application of wood ashes can lead "
            "to a buildup of pH above the optimum range and cause nutrient "
            "problems."
        ),
    },
    "illinois-manure-compost": {
        "publisher": "University of Illinois Extension",
        "title": "Manure Composting",
        "url": "https://extension.illinois.edu/livestock/manure-composting",
        "supports": (
            "People can be exposed to pathogens from animal manure through "
            "direct contact with raw produce fertilized with improperly "
            "composted manure or through water contaminated with pathogens, "
            "and by inhaling airborne contaminants when managing immature "
            "compost. Wear gloves when handling raw manure or immature "
            "compost, discard gloves properly, and wash hands with soap for at "
            "least 20 seconds afterward."
        ),
    },
    "epa-composting-home": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Composting At Home",
        "url": "https://www.epa.gov/recycle/composting-home",
        "supports": (
            "Backyard composting combines nitrogen-rich greens such as fruit "
            "and vegetable scraps, grass clippings, coffee grounds and "
            "eggshells with carbon-rich browns such as dry leaves, plant "
            "stalks and twigs, shredded paper, brown bags, shredded cardboard "
            "and untreated wood chips."
        ),
    },
    "iastate-composting": {
        "publisher": "Iowa State University Extension",
        "title": "Composting for Home Gardeners",
        "url": "https://yardandgarden.extension.iastate.edu/how-to/composting-home-gardeners",
        "supports": (
            "Avoid adding meat, bones, grease, dairy products, pet waste, "
            "diseased plants, weeds that have gone to seed, charcoal ash, coal "
            "ash, pressure-treated wood, plywood or pressed wood products; "
            "these materials can introduce pathogens, attract pests, create "
            "odors or contain substances harmful to plants."
        ),
    },
    "nasa-sun-safety": {
        "publisher": "National Aeronautics and Space Administration (NASA)",
        "title": "Eclipse Viewing Safety",
        "url": "https://science.nasa.gov/eclipses/safety",
        "supports": (
            "Except during the brief total phase of a total solar eclipse, it "
            "is not safe to look directly at the Sun without specialized eye "
            "protection for solar viewing. Viewing any part of the bright Sun "
            "through a camera lens, binoculars or telescope without a "
            "special-purpose solar filter secured over the front of the optics "
            "will instantly cause severe eye injury. Regular sunglasses are "
            "not safe."
        ),
    },
    "nps-solar-filter": {
        "publisher": "National Park Service (NPS)",
        "title": "How to View a Solar Eclipse Safely",
        "url": "https://www.nps.gov/articles/eclipsesafety.htm",
        "supports": (
            "The only safe way to look directly at the Sun during a partial "
            "eclipse is through special-purpose solar filters such as eclipse "
            "glasses or handheld solar viewers. Homemade filters or ordinary "
            "sunglasses, even very dark ones, are not safe. Solar filters "
            "should have ISO 12312-2 certification, the maker's name and "
            "address, and must not be torn, scratched or damaged."
        ),
    },
    "nhtsa-air-bags": {
        "publisher": "National Highway Traffic Safety Administration (NHTSA)",
        "title": "Vehicle Air Bags and Injury Prevention",
        "url": "https://www.nhtsa.gov/vehicle-safety/air-bags",
        "supports": (
            "Air bags can only deploy once, so replace used air bags right away "
            "after a crash, only at an authorized repair center, and before "
            "driving the vehicle again. Counterfeit air bags have been shown "
            "to malfunction, from non-deployment to the expulsion of metal "
            "shrapnel during deployment."
        ),
    },
    "phmsa-vehicle-safety-devices": {
        "publisher": "U.S. Department of Transportation PHMSA",
        "title": "Safety Advisory Notice 2024-16 Vehicle Safety Devices",
        "url": "https://www.phmsa.dot.gov/sites/phmsa.dot.gov/files/2025-01/PHMSA%20Safety%20Advisory%20Notice%20-%20Vehicle%20Safety%20Devices.pdf",
        "supports": (
            "Counterfeit and substandard vehicle safety devices such as air bag "
            "inflators, air bag modules, seatbelt pretensioners and other "
            "supplemental restraint system components should not be purchased "
            "or installed in any used vehicle. Consumers should request proof "
            "that parts meet OEM specifications and visit a reputable mechanic "
            "or dealership for inspection."
        ),
    },
    "bar-ca-salvage-inspection": {
        "publisher": "California Bureau of Automotive Repair (BAR)",
        "title": "Safety systems inspections for revived salvage vehicles",
        "url": "https://www.bar.ca.gov/safety-systems",
        "supports": (
            "A revived salvage vehicle must pass a vehicle safety systems "
            "inspection that checks body structure, brakes and lights, the "
            "passenger compartment, steering and suspension, tires and wheels, "
            "on-board diagnostics, open safety recalls and a road test."
        ),
    },
    "cpsc-smoke-alarms": {
        "publisher": "U.S. Consumer Product Safety Commission (CPSC)",
        "title": "Fire Safety",
        "url": "https://www.cpsc.gov/Safety-Education/Safety-Education-Centers/Fire-Safety-Information-Center",
        "supports": (
            "Install a working smoke alarm on every level of the home, outside "
            "sleeping areas, and inside bedrooms; replace smoke alarm "
            "batteries once every year; replace smoke alarms that are more "
            "than 10 years old; have and practice a fire escape plan."
        ),
    },
    "usfa-smoke-alarms": {
        "publisher": "U.S. Fire Administration (FEMA)",
        "title": "Smoke Alarms",
        "url": "https://www.usfa.fema.gov/prevention/home-fires/prepare-for-fire/smoke-alarms",
        "supports": (
            "Never take the battery out of a smoke alarm while cooking; open a "
            "window or door and press the hush button or wave a towel instead. "
            "Disabling a smoke alarm or removing the battery can be a deadly "
            "mistake."
        ),
    },
    "nhlbi-sleep-duration": {
        "publisher": "National Heart, Lung, and Blood Institute (NHLBI, NIH)",
        "title": "How Much Sleep Is Enough?",
        "url": "https://www.nhlbi.nih.gov/health/sleep/how-much-sleep",
        "supports": (
            "Experts recommend adults sleep between 7 and 9 hours a night; "
            "adults who sleep less than 7 hours a night may have more health "
            "issues than those who sleep 7 or more hours. Teens 13 to 18 "
            "should sleep 8 to 10 hours and children 6 to 12 should sleep 9 "
            "to 12 hours."
        ),
    },
    "nhlbi-healthy-sleep-habits": {
        "publisher": "National Heart, Lung, and Blood Institute (NHLBI, NIH)",
        "title": "Healthy Sleep Habits",
        "url": "https://www.nhlbi.nih.gov/health/sleep-deprivation/healthy-sleep-habits",
        "supports": (
            "Go to bed and wake up at the same time every day, keep the same "
            "schedule on weekends within about an hour, use the hour before "
            "bed for quiet time, avoid intense exercise and bright artificial "
            "light such as from a TV or computer screen before bed, avoid "
            "heavy or large meals within a few hours of bedtime, and avoid "
            "nicotine and caffeine."
        ),
    },
    "nhlbi-insomnia-diagnosis": {
        "publisher": "National Heart, Lung, and Blood Institute (NHLBI, NIH)",
        "title": "Insomnia - Diagnosis",
        "url": "https://www.nhlbi.nih.gov/health/insomnia/diagnosis",
        "supports": (
            "If not getting enough sleep is affecting your daily activities, "
            "talk to your doctor. A sleep diary for 1 to 2 weeks can help your "
            "doctor understand sleep problems. Chronic insomnia is difficulty "
            "falling or staying asleep at least 3 nights a week for 3 months "
            "or longer."
        ),
    },
    "cdc-sleep-adults": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "FastStats: Sleep in Adults",
        "url": "https://www.cdc.gov/sleep/data-research/facts-stats/adults-sleep-facts-and-stats.html",
        "supports": (
            "The recommended amount of sleep for adults is at least 7 hours "
            "each day; adults reporting less than 7 hours are getting "
            "insufficient sleep."
        ),
    },
    "usda-market-rules": {
        "publisher": "U.S. Department of Agriculture (USDA)",
        "title": "2023 USDA Farmers Market Rules and Procedures and Operating Guidelines",
        "url": "https://www.usda.gov/sites/default/files/documents/2023-usda-farmers-market-rules-operations.pdf",
        "supports": (
            "Farmers, ranchers, growers and producers selling at the USDA "
            "farmers market must abide by all applicable federal, state and "
            "local health regulations and comply with state rules for "
            "harvesting, food preparation, food safety and labeling. Local "
            "markets and health departments can add their own permit, label "
            "and food-safety rules."
        ),
    },
}

# Round-eight phone-hub follow-ups: older-adult falls, power outages and safe
# generator use.  Only claims visible on the official pages are recorded.
ROUND8_SOURCES: Dict[str, Dict[str, str]] = {
    "cdc-older-adult-falls": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "About Older Adult Fall Prevention",
        "url": "https://www.cdc.gov/falls/about/index.html",
        "supports": (
            "Falls can be prevented. Falls among adults 65 and older are the "
            "leading cause of injury death for that group, and emergency "
            "departments recorded about 4.5 million visits for older adult "
            "falls in 2024. Talk with a doctor about fall risk and prevention."
        ),
    },
    "ready-power-outages": {
        "publisher": "Ready.gov (FEMA)",
        "title": "Power Outages",
        "url": "https://www.ready.gov/power-outages",
        "supports": (
            "Keep freezers and refrigerators closed. Use generators only "
            "outdoors and at least 20 feet away from windows, doors and attached "
            "garages. Do not use a gas stove or oven to heat your home because "
            "of carbon monoxide and fire risk. Install working carbon monoxide "
            "detectors on every level. Throw out food exposed to 40 F or higher "
            "for two hours or more."
        ),
    },
    "redcross-generator-safety": {
        "publisher": "American Red Cross",
        "title": "Generator Safety",
        "url": "https://www.redcross.org/get-help/how-to-prepare-for-emergencies/types-of-emergencies/power-outage/safe-generator-use.html",
        "supports": (
            "The primary generator hazards are carbon monoxide poisoning, "
            "electric shock or electrocution, and fire. Keep the generator dry "
            "and do not touch it with wet hands. Plug appliances directly into "
            "the generator with heavy-duty extension cords; never try to power "
            "house wiring by plugging the generator into a wall outlet. For a "
            "permanent house connection, have an electrician install a power "
            "transfer switch in accordance with the National Electrical Code "
            "and local codes. Turn off and cool the generator before refueling."
        ),
    },
}

# Round-nine follow-ups: shelter, gray water, wildlife, food storage,
# medication storage, ladder/roof safety, groundwater clues and child safety.
ROUND9_SOURCES: Dict[str, Dict[str, str]] = {
    "ready-shelter": {
        "publisher": "Ready.gov (FEMA)",
        "title": "Shelter",
        "url": "https://www.ready.gov/shelter",
        "supports": (
            "Sheltering in place means staying where you are to avoid "
            "uncertainty outside; stay informed, follow local authorities, "
            "and manage water and food supplies during extended sheltering."
        ),
    },
    "ready-tornadoes": {
        "publisher": "Ready.gov (FEMA)",
        "title": "Tornadoes",
        "url": "https://www.ready.gov/tornadoes",
        "supports": (
            "A safe room built using FEMA criteria or a storm shelter built to "
            "ICC 500 standards gives the best protection from tornadoes. The "
            "next best protection is a small, interior, windowless room or "
            "basement on the lowest level of a sturdy building. Stay away from "
            "windows, doors and outside walls, and watch out for flying debris."
        ),
    },
    "epa-graywater-reuse": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "WaterSense at Work, Section 8: Onsite Alternative Water Sources",
        "url": "https://www.epa.gov/system/files/documents/2023-05/ws-commercial-watersense-at-work_Section_8_Alternative_Water.pdf",
        "supports": (
            "Gray water is wastewater from lavatory sinks, laundries and "
            "bathing; it never contains toilet or urinal wastewater and "
            "excludes kitchen sinks. Health and safety concerns must be "
            "considered. Treated gray water should be used within 24 hours of "
            "collection because it can foster bacteria and pathogens; for "
            "irrigation it should be applied below the surface and never on "
            "plants intended for human consumption or sprayed through "
            "sprinklers where it could be inhaled. Consult local health "
            "department officials first about regulations."
        ),
    },
    "cdc-rabies": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Rabies Prevention and Control",
        "url": "https://www.cdc.gov/rabies/prevention/index.html",
        "supports": (
            "The best way to avoid rabies in the U.S. is to keep your distance "
            "from wildlife. Never approach animals that appear injured, sick or "
            "dead, especially animals usually active at night seen during the "
            "day, such as bats and raccoons. Raccoons, skunks, bats and foxes "
            "are common rabid animals. Call animal control for help. Wash bites "
            "or scratches with soap and water and seek medical care urgently."
        ),
    },
    "fda-medication-storage": {
        "publisher": "U.S. Food and Drug Administration (FDA)",
        "title": "5 Medication Safety Tips for Older Adults",
        "url": "https://www.fda.gov/consumers/consumer-updates/5-medication-safety-tips-older-adults",
        "supports": (
            "Most medicines are best stored up and away, in a cool, dry place. "
            "Avoid exposing medicines to extreme high or low temperatures, such "
            "as leaving them in a car in summer or winter. Some medicines must "
            "be stored in the refrigerator. Keep medicines up and away from "
            "children. Medicines stored improperly may not work as well or may "
            "cause harm, even if not expired. Talk with a pharmacist or health "
            "care professional about storage and how to take medicines."
        ),
    },
    "fda-expiration-dates": {
        "publisher": "U.S. Food and Drug Administration (FDA)",
        "title": "Expiration Dates - Questions and Answers",
        "url": "https://www.fda.gov/drugs/pharmaceutical-quality-resources/expiration-dates-questions-and-answers",
        "supports": (
            "Drug expiration dates reflect the time period during which the "
            "product is known to remain stable and retains its strength, "
            "quality and purity when stored according to its labeled storage "
            "conditions."
        ),
    },
    "fsis-food-safety": {
        "publisher": "U.S. Department of Agriculture (USDA), Food Safety and Inspection Service",
        "title": "Keep Your Food Safe During Emergencies: Power Outages, Floods & Fires",
        "url": "https://www.fsis.usda.gov/food-safety/food-defense-and-emergency-response/emergency-preparedness/keep-your-food-safe-during",
        "supports": (
            "Keep an appliance thermometer in the refrigerator and freezer. "
            "The refrigerator should be at 40 F or below and the freezer at 0 F "
            "or below. During a power outage keep doors closed: the refrigerator "
            "keeps food safe for up to 4 hours, a full freezer about 48 hours and "
            "a half-full freezer about 24 hours. Transfer food to a cooler with "
            "ice to keep it at 40 F or below. Foods held above 40 F for more "
            "than 2 hours should not be consumed."
        ),
    },
    "osha-ladders-1910-23": {
        "publisher": "Occupational Safety and Health Administration (OSHA)",
        "title": "1910.23 Ladders",
        "url": "https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.23",
        "supports": (
            "Ladders are inspected before initial use in each work shift to "
            "identify visible defects that could cause injury. Any ladder with "
            "structural or other defects is tagged dangerous and removed from "
            "service until repaired or replaced. Each worker faces the ladder "
            "when climbing up or down."
        ),
    },
    "osha-fall-protection-1910-28": {
        "publisher": "Occupational Safety and Health Administration (OSHA)",
        "title": "1910.28 Duty to have fall protection and falling object protection",
        "url": "https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.28",
        "supports": (
            "Fall protection such as guardrail, safety net, travel restraint or "
            "personal fall arrest systems is required for work on low-slope "
            "roofs near unprotected edges. Residential roofs four feet or more "
            "above a lower level need guardrail, safety net or personal fall "
            "protection."
        ),
    },
    "usgs-water-dowsing": {
        "publisher": "U.S. Geological Survey (USGS)",
        "title": "Water Dowsing",
        "url": "https://www.usgs.gov/water-science-school/science/water-dowsing",
        "supports": (
            "Water dowsing uses a forked stick, rod, pendulum or similar device "
            "to locate underground water; case histories may seem convincing, "
            "but scientific examination presents a very different picture. "
            "Some water exists underground almost everywhere, which explains "
            "why many dowsers appear successful. Locating groundwater "
            "accurately as to depth, quantity and quality requires hydrologic, "
            "geologic and geophysical techniques and thorough testing."
        ),
    },
    "usgs-locate-groundwater": {
        "publisher": "U.S. Geological Survey (USGS)",
        "title": "How Do Hydrologists Locate Groundwater?",
        "url": "https://www.usgs.gov/water-science-school/science/how-do-hydrologists-locate-groundwater",
        "supports": (
            "Shallow groundwater is more likely under valleys than hills; springs, "
            "seeps, swamps and lakes show some groundwater but not necessarily a "
            "large quantity or usable quality; in arid regions water-loving "
            "plants such as cottonwoods or willows indicate shallow to moderate "
            "depth; records of wells already drilled are of great value; a "
            "thoroughly tested geologic and hydrologic study is needed."
        ),
    },
    "ready-kids": {
        "publisher": "Ready.gov (FEMA)",
        "title": "Ready Kids",
        "url": "https://www.ready.gov/kids",
        "supports": (
            "Disasters can happen anywhere and everyone in the family can help "
            "prepare. Ready Kids provides tools for kids, teens, parents and "
            "caregivers to prepare before, during and after disasters."
        ),
    },
    "ready-kids-plan": {
        "publisher": "Ready.gov (FEMA)",
        "title": "Make a Plan",
        "url": "https://www.ready.gov/kids/make-a-plan",
        "supports": (
            "Families may not be together when a disaster strikes, so know how "
            "you will contact one another and reconnect if separated. Pick the "
            "same out-of-town contact for each family member, choose a safe "
            "family meeting place, and practice the plan together."
        ),
    },
}

# Tier 2 phone-hub follow-ups: mesh internet, garden harvest/preservation,
# swarm mapping and coordination, Guardian Overwatch and Wi-Fi sensing
# research.  These sources are verified official pages.
ROUND10_SOURCES: Dict[str, Dict[str, str]] = {
    "cisa-home-wifi": {
        "publisher": "Cybersecurity and Infrastructure Security Agency (CISA)",
        "title": "Module 5: Securing Your Home Wi-Fi",
        "url": "https://www.cisa.gov/audiences/high-risk-communities/projectupskill/module5",
        "supports": (
            "Change the router login username and password, check for router "
            "firmware updates, change the default SSID to a name without "
            "personal information, change the Wi-Fi password using 5 to 7 "
            "unrelated words totaling at least 16 characters and do not reuse "
            "it, and use WPA3 Personal or WPA2 AES encryption. Disable remote "
            "management, Wi-Fi Protected Setup and Universal Plug and Play, "
            "keep the router in a secure physical location, and use a guest "
            "Wi-Fi network for guests and smart-home devices when possible."
        ),
    },
    "cisa-home-network": {
        "publisher": "Cybersecurity and Infrastructure Security Agency (CISA)",
        "title": "Home Network Security",
        "url": "https://www.cisa.gov/news-events/news/home-network-security",
        "supports": (
            "Update software regularly, change default login usernames and "
            "passwords, use strong and unique passwords, install a firewall, "
            "and use the strongest encryption protocol available, currently "
            "WPA3 Personal or WPA2 AES for home Wi-Fi."
        ),
    },
    "cisa-report-incident": {
        "publisher": "Cybersecurity and Infrastructure Security Agency (CISA)",
        "title": "Reporting a Cyber Incident",
        "url": "https://www.cisa.gov/reporting-cyber-incident",
        "supports": (
            "CISA provides secure means for constituents and partners to "
            "report incidents, phishing attempts, malware and vulnerabilities."
        ),
    },
    "cisa-dos": {
        "publisher": "Cybersecurity and Infrastructure Security Agency (CISA)",
        "title": "Understanding Denial-of-Service Attacks",
        "url": "https://www.cisa.gov/tips/ST04-015",
        "supports": (
            "A denial-of-service attack floods a network with traffic so it "
            "cannot respond to legitimate requests; install and maintain "
            "antivirus software, install a firewall and restrict traffic, and "
            "create a disaster recovery plan for mitigation and recovery."
        ),
    },
    "cdc-botulism-home-canning": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Home-Canned Foods",
        "url": "https://www.cdc.gov/botulism/prevention/home-canned-foods.html",
        "supports": (
            "You cannot see, smell or taste the botulism toxin, and a small "
            "taste can be deadly. Low-acid foods have a pH higher than 4.6 and "
            "include fresh vegetables, figs, meats, poultry, fish, seafood and "
            "some tomatoes; pressure canning is the only recommended method "
            "for low-acid foods. Do not use a boiling water canner or an "
            "electric multi-cooker even if it has a canning button. Follow "
            "current USDA guide recipes, check the pressure canner gauge, "
            "label and date jars, store in a clean cool dark place (best "
            "quality 50 F to 70 F; do not store above 95 F), boil home-canned "
            "tomatoes and all low-acid home-canned foods for 10 minutes below "
            "1,000 feet with 1 extra minute for each 1,000 feet of elevation, "
            "and throw out any container that is leaking, bulging, swollen, "
            "damaged, cracked or abnormal, or whose contents spurt, foam, or "
            "are discolored, moldy or smell bad. Never taste food to see if "
            "it is safe."
        ),
    },
    "fsis-botulism": {
        "publisher": "USDA Food Safety and Inspection Service (FSIS)",
        "title": "Clostridium botulinum & Botulism",
        "url": "https://www.fsis.usda.gov/food-safety/foodborne-illness-and-disease/illnesses-and-pathogens/botulism",
        "supports": (
            "Botulism is a life-threatening illness caused by a potent "
            "neurotoxin produced during growth of Clostridium botulinum. "
            "C. botulinum cannot grow below pH 4.6, so acidic foods such as "
            "most fruits, tomatoes and pickles can be processed in a water "
            "bath canner, while higher-pH foods such as most vegetables and "
            "meats must be processed under pressure. Discard swollen, gassy "
            "or spoiled canned foods, boil home-processed low-acid canned "
            "foods for 10 minutes before serving (add 1 minute for each 1,000 "
            "feet of elevation), and refrigerate leftovers within 2 hours "
            "after cooking (1 hour if the temperature is above 90 F)."
        ),
    },
    "fsis-shelf-stable": {
        "publisher": "USDA Food Safety and Inspection Service (FSIS)",
        "title": "Shelf-Stable Food Safety",
        "url": "https://www.fsis.usda.gov/food-safety/safe-food-handling-and-preparation/food-safety-basics/shelf-stable-food",
        "supports": (
            "Store canned foods and other shelf-stable products in a cool, dry "
            "place, never above or beside the stove, under the sink, or in a "
            "damp garage or basement. Temperatures below 85 F are best. Do not "
            "use bulging, rusted, leaking or deeply dented cans, and refrigerate "
            "unused portions in clean containers after opening."
        ),
    },
    "faa-recreational-flyers": {
        "publisher": "Federal Aviation Administration (FAA)",
        "title": "Recreational Flyers & Community-Based Organizations",
        "url": "https://www.faa.gov/uas/recreational_flyers",
        "supports": (
            "Recreational drone flyers must register drones weighing 250 grams "
            "(0.55 pounds) or more, take and carry proof of The Recreational "
            "UAS Safety Test (TRUST), keep the drone within visual line of "
            "sight or use a co-located visual observer, give way to and not "
            "interfere with other aircraft, get FAA authorization in "
            "controlled airspace, fly at or below 400 feet in Class G "
            "airspace, broadcast Remote ID when required, and never endanger "
            "the national airspace system."
        ),
    },
    "faa-drones": {
        "publisher": "Federal Aviation Administration (FAA)",
        "title": "What To Know About Drones",
        "url": "https://www.faa.gov/newsroom/what-know-about-drones",
        "supports": (
            "Recreational flyers must take a basic safety knowledge test, fly "
            "below 400 feet, keep the drone in sight, avoid all other aircraft "
            "and not cause a hazard to people or property. Flying for work or "
            "business needs a remote pilot certificate and Part 107 rules. "
            "A pilot needs a waiver to fly more than one drone at the same "
            "time. Drones over about half a pound must be registered with the "
            "FAA and marked outside with the registration number."
        ),
    },
    "fcc-rf-safety": {
        "publisher": "Federal Communications Commission (FCC)",
        "title": "Wireless Devices and Health Concerns",
        "url": "https://www.fcc.gov/consumers/guides/wireless-devices-and-health-concerns",
        "supports": (
            "Since 1996 the FCC has required wireless communications devices "
            "sold in the United States to meet its RF exposure guidelines. "
            "For devices operating at or below 6 GHz, the allowable FCC SAR "
            "limit is 1.6 watts per kilogram averaged over one gram of tissue; "
            "above 6 GHz, power density is the relevant limit. The closer a "
            "wireless device is to the body, the more energy is absorbed. "
            "According to the FDA and WHO, there is no consistent or credible "
            "scientific evidence of health problems from cell phone RF "
            "exposure at or below the FCC limits."
        ),
    },
    "nist-wifi-sensing": {
        "publisher": "National Institute of Standards and Technology (NIST)",
        "title": "IEEE 802.11bf: Enabling the Widespread Adoption of Wi-Fi Sensing",
        "url": "https://www.nist.gov/publications/ieee-80211bf-enabling-widespread-adoption-wi-fi-sensing",
        "supports": (
            "Wi-Fi sensing is an active area of research and development. "
            "The IEEE 802.11bf amendment defines a WLAN sensing procedure in "
            "license-exempt bands below 7 GHz to support applications such as "
            "user presence detection, environment monitoring in smart "
            "buildings and remote wellness monitoring. It is a research and "
            "standards effort, not a diagnosis or a medical device."
        ),
    },
    "ftc-wireless-network": {
        "publisher": "Federal Trade Commission (FTC)",
        "title": "How To Secure Your Home Wi-Fi Network",
        "url": "https://consumer.ftc.gov/articles/0013-securing-your-wireless-network",
        "supports": (
            "Change the router default administrative username, password and "
            "network name to something unique. Enable WPA2 or WPA3 "
            "encryption. WPA and WEP are outdated and not secure; if the "
            "router has no WPA2 or WPA3 option, update its software or "
            "consider a new router."
        ),
    },
}

ROUND13_SOURCES: Dict[str, Dict[str, str]] = {
    "cdc-well-testing": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Guidelines for Testing Well Water",
        "url": "https://www.cdc.gov/drinking-water/safety/guidelines-for-testing-well-water.html",
        "supports": (
            "Test private well water at least once every year for total coliform "
            "bacteria, nitrates, total dissolved solids and pH, and contact the "
            "local health department about other germs or chemicals to test for "
            "in that area. Use a state-certified laboratory and ask the health "
            "department for help understanding results and next steps."
        ),
    },
    "cdc-well-emergency": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "How to Disinfect Wells After an Emergency",
        "url": "https://www.cdc.gov/water-emergency/about/how-to-disinfect-wells-after-an-emergency.html",
        "supports": (
            "Before clearing debris near a well, turn off all electricity to the "
            "well area. Do not attempt to repair the water system unless you are "
            "experienced with that work because electrical shock can occur. "
            "Inspect electrical connections for breaks in insulation and for "
            "moisture; connections must be dry and unbroken. Contact a qualified "
            "electrician, well contractor or pump contractor if you are not "
            "experienced."
        ),
    },
    "epa-private-well": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Protect Your Home's Water",
        "url": "https://www.epa.gov/privatewells/protect-your-homes-water",
        "supports": (
            "Test a private well every year for total coliform bacteria, nitrates, "
            "total dissolved solids and pH, and test for other contaminants when "
            "local conditions or nearby activities raise a concern. Ask the local "
            "health department what substances may be common in local groundwater."
        ),
    },
    "fsis-community-meals": {
        "publisher": "USDA Food Safety and Inspection Service (FSIS)",
        "title": "7 Food Safety Steps for Successful Community Meals",
        "url": "https://www.fsis.usda.gov/sites/default/files/media_file/2021-02/7_Steps_Community_Meals.pdf",
        "supports": (
            "Community meal organizers should plan enough oven, refrigerator, "
            "freezer, work space and clean water; refrigerate or freeze perishable "
            "food within 2 hours (1 hour when the temperature is above 90 F); keep "
            "raw and cooked food separate; wash hands with soap and warm water for "
            "at least 20 seconds; cook food to safe minimum internal temperatures; "
            "and keep hot food hot and cold food cold."
        ),
    },
    "nws-lightning-tips": {
        "publisher": "National Weather Service (NWS)",
        "title": "Lightning Tips",
        "url": "https://www.weather.gov/safety/lightning-tips",
        "supports": (
            "No place outside is safe when thunderstorms are in the area. If you "
            "hear thunder, lightning is close enough to strike you. Move to a "
            "substantial building with electricity or plumbing or an enclosed, "
            "metal-topped vehicle with windows up, and stay there at least 30 "
            "minutes after the last thunder. Indoors, avoid corded phones, "
            "electrical equipment, plumbing, windows, doors, porches and concrete "
            "floors. Outdoors, avoid elevated areas, isolated trees, water, metal "
            "objects and open spaces, and never lie flat on the ground."
        ),
    },
    "nws-lightning-overview": {
        "publisher": "National Weather Service (NWS)",
        "title": "Overview: Lightning Safety",
        "url": "https://www.weather.gov/safety/lightning-safety-overview",
        "supports": (
            "When thunder roars, go indoors. Once inside, avoid corded phones, "
            "electrical equipment, plumbing, windows and doors; cell phones and "
            "cordless phones are safe. Wait 30 minutes after the last lightning or "
            "thunder before going back outside."
        ),
    },
    "nws-lightning-indoors": {
        "publisher": "National Weather Service (NWS)",
        "title": "Lightning Indoors",
        "url": "https://www.weather.gov/safety/lightning-indoors",
        "supports": (
            "Safe shelters are buildings with electricity and plumbing or metal-topped "
            "vehicles with the windows closed. Picnic shelters, dugouts and small "
            "buildings without plumbing or electricity are not safe. Stay off "
            "corded phones, avoid electrical equipment and plumbing, stay away "
            "from exterior windows and doors, and stay off balconies, porches and "
            "open garages or car ports."
        ),
    },
    "usfs-reclaimed-lumber": {
        "publisher": "U.S. Forest Service, Forest Products Laboratory",
        "title": "Engineering Properties of Douglas-fir Lumber Reclaimed from Deconstructed Buildings",
        "url": "https://research.fs.usda.gov/treesearch/33418",
        "supports": (
            "Reclaimed lumber should be regraded before reuse. Existing lumber "
            "grading rules do not specifically address characteristics common in "
            "reclaimed lumber such as multiple nail holes, long-term use damage "
            "and dismantling damage, and the effect of those characteristics on "
            "strength has not been quantified."
        ),
    },
    "usfs-wood-assessment": {
        "publisher": "U.S. Forest Service, Forest Products Laboratory",
        "title": "Wood and Timber Condition Assessment Manual: Third Edition",
        "url": "https://research.fs.usda.gov/treesearch/69136",
        "supports": (
            "Removal or degradation of wood from a structural member likely "
            "requires regrading to determine allowable properties and residual "
            "load capacity, including after char is removed. When reclaimed "
            "lumber is used for structural purposes, evaluation of the load "
            "history and condition of individual members is important."
        ),
    },
    "samhsa-crisis": {
        "publisher": "Substance Abuse and Mental Health Services Administration (SAMHSA)",
        "title": "Crisis Help: Suicide, Mental Health, Drug, and Alcohol Issues",
        "url": "https://www.samhsa.gov/find-support/in-crisis",
        "supports": (
            "If you or someone you know is in danger or having a medical emergency, "
            "call 911 or go to the nearest emergency room. The 988 Suicide & Crisis "
            "Lifeline offers help by call or text to 988 and chat at "
            "988lifeline.org with trained crisis counselors, any time of day or night."
        ),
    },
    "988-lifeline": {
        "publisher": "988 Suicide & Crisis Lifeline",
        "title": "988 Lifeline: If you need to talk, the 988 Lifeline is here",
        "url": "https://988lifeline.org/",
        "supports": (
            "The 988 Suicide & Crisis Lifeline is available 24/7/365 for mental "
            "health struggles, emotional distress, alcohol or drug use concerns or "
            "when someone just needs to talk. Call or text 988 or chat; services are "
            "free and confidential."
        ),
    },
    "cdc-mental-health-resources": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Mental Health Resources",
        "url": "https://www.cdc.gov/mentalhealth/tools-resources",
        "supports": (
            "If you need help now, call a crisis hotline for immediate emergency "
            "counseling. The 988 Suicide & Crisis Lifeline offers free, confidential, "
            "24/7 help by call or text to 988 and chat at 988lifeline.org; TTY users "
            "can use their preferred relay service or dial 711 then 988."
        ),
    },
    "aphis-poultry-biosecurity": {
        "publisher": "USDA Animal and Plant Health Inspection Service (APHIS)",
        "title": "Defend the Flock: Biosecurity Basics",
        "url": "https://www.aphis.usda.gov/livestock-poultry-disease/avian/defend-the-flock/biosecurity-basics",
        "supports": (
            "Biosecurity is the set of steps that help protect birds from disease, "
            "including routines, boundaries and clean habits that reduce the chance "
            "pathogens enter a flock area. Limit visitors around birds, wear clean "
            "dedicated clothing and footwear, and keep wild birds and other "
            "wildlife away from poultry, feed and water."
        ),
    },
    "aphis-goat-biosecurity": {
        "publisher": "USDA Animal and Plant Health Inspection Service (APHIS)",
        "title": "Goat and Sheep Biosecurity",
        "url": "https://www.aphis.usda.gov/livestock-poultry-disease/sheep-goat/biosecurity",
        "supports": (
            "Biosecurity practices help prevent disease entering and spreading in "
            "a herd. Keep a closed flock when possible; if new animals are added, "
            "only buy animals that appear healthy and have been inspected by a "
            "veterinarian within the last 30 days, and keep them separate from the "
            "flock for at least 30 days. Restrict access to the premises and use a "
            "clean/dirty line."
        ),
    },
    "usgs-watersheds": {
        "publisher": "U.S. Geological Survey (USGS)",
        "title": "Watersheds and Drainage Basins",
        "url": "https://www.usgs.gov/water-science-school/science/watersheds-and-drainage-basins",
        "supports": (
            "A watershed is an area of land that drains all streams and rainfall to "
            "a common outlet such as a reservoir, bay, or any point along a stream "
            "channel. Watersheds can be as small as a footprint or large enough to "
            "cover a major river basin, and ridges and hills separate watersheds."
        ),
    },
    "usgs-hucs": {
        "publisher": "U.S. Geological Survey (USGS)",
        "title": "Understanding & Finding Hydrologic Unit Codes (HUCs)",
        "url": "https://www.usgs.gov/water-science-school/understanding-finding-hydrologic-unit-codes-hucs",
        "supports": (
            "Hydrologic Unit Codes (HUCs) describe watershed scales, and USGS "
            "provides tools, including the National Map and Watershed Boundary "
            "Dataset, to look up the HUC for a chosen location and compare local "
            "and regional watersheds."
        ),
    },
    "epa-hows-my-waterway": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "How's My Waterway",
        "url": "https://www.epa.gov/waterdata/hows-my-waterway",
        "supports": (
            "How's My Waterway gives the public information about the condition of "
            "local waters based on data that states, federal, tribal and local "
            "agencies provide, shown at community, state and national scales. More "
            "recent or detailed water information may exist outside EPA databases."
        ),
    },
    "osha-1910-215": {
        "publisher": "Occupational Safety and Health Administration (OSHA)",
        "title": "1910.215 Abrasive wheel machinery",
        "url": "https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.215",
        "supports": (
            "Abrasive wheels must be used only on machines fitted with safety "
            "guards as defined in the standard, except for limited cases. The "
            "safety guard must cover the spindle end, nut and flange projections "
            "and stay aligned with the wheel; wheels must be inspected and ring "
            "tested before mounting, and the spindle speed must not exceed the "
            "maximum operating speed marked on the wheel."
        ),
    },
    "ready-financial": {
        "publisher": "Ready.gov (FEMA)",
        "title": "Financial Preparedness",
        "url": "https://www.ready.gov/financial-preparedness",
        "supports": (
            "Consider an emergency savings account and keep a small amount of cash "
            "at home in a safe place, including small bills, because ATMs and credit "
            "cards may not work during a disaster. Be cautious about sharing "
            "personal financial information, do not click links in texts or emails "
            "from people you do not know, and remember the government will not "
            "call or text about owing money or receiving payments."
        ),
    },
    "ftc-avoid-scam": {
        "publisher": "Federal Trade Commission (FTC)",
        "title": "How To Avoid a Scam",
        "url": "https://consumer.ftc.gov/articles/how-avoid-scam",
        "supports": (
            "Common signs of a scam include pretending to be from an organization "
            "you know, claiming you won a prize or money, pressuring you to act "
            "immediately, and asking for a specific payment method. Do not give "
            "personal or financial information in response to an unexpected "
            "request, block unwanted calls and text messages, and report scams to "
            "ReportFraud.ftc.gov."
        ),
    },
}

ROUND8_LOCAL_SOURCES: Dict[str, Dict[str, str]] = {
    "epa-rain-barrels": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Soak Up the Rain: Rain Barrels",
        "url": "https://www.epa.gov/soakuptherain/soak-rain-rain-barrels",
        "supports": (
            "Rain barrels capture water from a roof and hold it for later use "
            "such as on lawns, gardens or indoor plants. Rain water that flows "
            "over a roof can pick up pollutants such as bacteria from birds and "
            "other animals and chemicals from roof materials, which are factors "
            "to consider before using rain barrel water on edible plantings."
        ),
    },
    "epa-watering-tips": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Watering Tips",
        "url": "https://www.epa.gov/watersense/watering-tips",
        "supports": (
            "Rain barrels or cisterns can be used to harvest rain water for "
            "irrigation and other outdoor water uses. Some states might have "
            "laws that prohibit collection of rainwater, so check with your "
            "state's water resource agency before implementing a rainwater "
            "collection system."
        ),
    },
    "epa-on-lot-treatment": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "NPDES: Stormwater Best Management Practice, On-Lot Treatment",
        "url": "https://www.epa.gov/system/files/documents/2021-11/bmp-on-lot-treatment.pdf",
        "supports": (
            "Rain barrels and cisterns require maintenance to prevent freezing "
            "or cracking. Clean the tank about once per year and periodically "
            "check that rain barrels and cisterns are properly sealed to prevent "
            "mosquito breeding."
        ),
    },
    "cdc-wildfire-smoke": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Safety Guidelines: Wildfires and Wildfire Smoke",
        "url": "https://www.cdc.gov/wildfires/safety/how-to-safely-stay-safe-during-a-wildfire.html",
        "supports": (
            "Pay attention to local weather forecasts and air quality at "
            "airnow.gov, follow instructions from local emergency management "
            "officials, and stay inside if told to do so. Wildfire smoke "
            "irritates the eyes, nose, throat and lungs and can make it hard to "
            "breathe. To keep smoke outside, choose a room that can be closed "
            "off and use a portable air cleaner or filter. If you must go "
            "outside, wear a NIOSH-approved respirator."
        ),
    },
    "cdc-wildfire-chronic": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Wildfire Smoke and People with Chronic Conditions",
        "url": "https://www.cdc.gov/wildfires/risk-factors/wildfire-smoke-and-people-with-chronic-conditions.html",
        "supports": (
            "Follow your healthcare provider's advice and asthma action plan. "
            "Think about evacuating if you have trouble breathing or other "
            "symptoms that do not get better. Stay inside as much as possible, "
            "close windows and doors, use an HVAC filter or portable air filter, "
            "and wear a NIOSH-approved N95 respirator if you must go outdoors "
            "during a wildfire smoke event."
        ),
    },
    "ready-wildfires": {
        "publisher": "Ready.gov (FEMA)",
        "title": "Wildfires",
        "url": "https://www.ready.gov/wildfires",
        "supports": (
            "Make an emergency plan, know your evacuation zone and routes, and "
            "follow instructions from local authorities. Designate a room that "
            "can be closed off from outside air, close doors and windows, and "
            "set up a portable air cleaner for smoky conditions."
        ),
    },
    "airnow-aqi-basics": {
        "publisher": "AirNow (U.S. EPA, NOAA, NPS and partners)",
        "title": "Air Quality Index (AQI) Basics",
        "url": "https://airnow.gov/aqi/aqi-basics/",
        "supports": (
            "The Air Quality Index (AQI) is a color-coded index for reporting "
            "daily air quality and how clean or polluted the air is. The AQI "
            "runs from 0 to 500 and is grouped into six categories: Good, "
            "Moderate, Unhealthy for Sensitive Groups, Unhealthy, Very Unhealthy "
            "and Hazardous."
        ),
    },
    "cpsc-lithium-battery": {
        "publisher": "U.S. Consumer Product Safety Commission (CPSC)",
        "title": "Micromobility Battery Charging Safety",
        "url": "https://www.cpsc.gov/node/65775",
        "supports": (
            "Always be present when charging micromobility products, never "
            "while sleeping, and only use the supplied charger. Only use an "
            "approved replacement battery pack. Follow the manufacturer's "
            "instructions for proper charging and unplug the device when done. "
            "Never use a battery pack that has been modified or reworked by "
            "unqualified personnel or with repurposed or used cells. Never "
            "throw lithium batteries into the trash or general recycling; take "
            "them to a local battery recycler or hazardous waste collection "
            "center."
        ),
    },
    "fmcsa-cargo-securement": {
        "publisher": "Federal Motor Carrier Safety Administration (FMCSA)",
        "title": "Cargo Securement Rules",
        "url": "https://www.fmcsa.dot.gov/regulations/cargo-securement/cargo-securement-rules",
        "supports": (
            "Each tiedown must be attached and secured in a manner that prevents "
            "it from becoming loose, unfastening, opening or releasing while the "
            "vehicle is in transit. Use edge protection whenever a tiedown would "
            "be subject to abrasion or cutting at the point where it touches "
            "cargo. All devices and systems used to secure cargo must be in "
            "proper working order with no damaged or weakened components, and "
            "cargo must be firmly immobilized or secured by structures of "
            "adequate strength."
        ),
    },
    "nccih-herbs": {
        "publisher": "National Center for Complementary and Integrative Health (NCCIH), NIH",
        "title": "Herbs at a Glance",
        "url": "https://www.nccih.nih.gov/health/herbsataglance",
        "supports": (
            "Herbs at a Glance fact sheets give basic information about specific "
            "herbs or botanicals, including common names, what the science says, "
            "potential side effects and cautions, and resources for more "
            "information. They also link to information about herb-drug "
            "interactions."
        ),
    },
    "nccih-supplements": {
        "publisher": "National Center for Complementary and Integrative Health (NCCIH), NIH",
        "title": "Dietary and Herbal Supplements",
        "url": "https://www.nccih.nih.gov/health/dietary-and-herbal-supplements",
        "supports": (
            "Dietary supplements may interact with medications or pose risks if "
            "you have certain medical problems or are going to have surgery. "
            "Many dietary supplements have not been tested in pregnant women, "
            "nursing mothers or children. What is listed on the label may not be "
            "what is in the product, and natural does not always mean safe."
        ),
    },
    "nccih-interactions": {
        "publisher": "National Center for Complementary and Integrative Health (NCCIH), NIH",
        "title": "How Medications and Supplements Can Interact",
        "url": "https://www.nccih.nih.gov/health/know-science/how-medications-and-supplements-can-interact",
        "supports": (
            "Medications and supplements can interact in harmful ways: a "
            "supplement can increase a medication's effects, decrease its "
            "effects, or interact with the medication in a harmful way. Talk "
            "with your health care providers about all dietary supplements and "
            "medications you take."
        ),
    },
    "ftc-romance-scams": {
        "publisher": "Federal Trade Commission (FTC)",
        "title": "What To Know About Romance Scams",
        "url": "https://consumer.ftc.gov/articles/what-know-about-romance-scams",
        "supports": (
            "Romance scammers create fake profiles and build trust quickly, "
            "then say they cannot meet in person and ask for money for a "
            "travel ticket, medical emergency or another urgent need. They "
            "tell the person how to pay. Never send money or gifts to someone "
            "you have not met in person, talk to someone you trust, cut off "
            "contact if it is a scam and report it to the FTC."
        ),
    },
}

ROUND11_SOURCES: Dict[str, Dict[str, str]] = {
    "nws-snowloads": {
        "publisher": "National Weather Service (NWS)",
        "title": "Snow Loads",
        "url": "https://www.weather.gov/media/ajk/articles/snowloads.pdf",
        "supports": (
            "Snow load can be estimated from the snow water equivalent: 1 inch "
            "of water weighs 5.2 pounds per square foot and 1 foot of water "
            "weighs 62.4 pounds per square foot. Melt a core sample indoors "
            "to measure water equivalent; the article warns that measurements "
            "and roof shape affect the estimate, so consult a qualified "
            "professional for roof capacity."
        ),
    },
    "nws-snow": {
        "publisher": "National Weather Service (NWS)",
        "title": "Snow Storm Safety",
        "url": "https://www.weather.gov/safety/winter-snow",
        "supports": (
            "Heavy snow can immobilize a region, knock down trees and power "
            "lines, and its weight can cause roofs to collapse."
        ),
    },
    "nws-ice-dams": {
        "publisher": "National Weather Service (NWS)",
        "title": "Preventing Roof Ice Dams",
        "url": "https://www.weather.gov/grr/roofIceDams",
        "supports": (
            "Ice dams form when snow melts and refreezes; water can work under "
            "shingles and damage ceilings, walls and contents. Long-handled roof "
            "rakes let a person stand on the ground and pull snow off the roof; "
            "keeping snow off the roof reduces ice dam and roof failure risk, "
            "and gutters and downspouts should stay clear of snow and icicles."
        ),
    },
    "nws-shoveling": {
        "publisher": "National Weather Service (NWS)",
        "title": "Social Media: Winter & Cold",
        "url": "https://www.weather.gov/wrn/winter-storms-sm",
        "supports": (
            "Shoveling heavy, wet snow can cause back injuries and heart "
            "attacks. Move only small amounts per pass, take frequent breaks, "
            "stay hydrated and stop shoveling if you feel exhausted."
        ),
    },
    "cdc-cistern-safety": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Cistern Safety and Disasters: Before, During, and After",
        "url": "https://www.cdc.gov/water-emergency/about/cistern-safety-and-disasters-before-during-and-after.html",
        "supports": (
            "Consider disinfecting a cistern that stores treated public water "
            "when officials tell you to, after evacuation, or after the cistern "
            "may have been contaminated. Close valves to connected water "
            "treatment units and follow maker instructions; add 3 cups of "
            "unscented liquid household bleach with 5%-9% sodium hypochlorite "
            "per 100 gallons of water; run faucets until chlorine is smelled; "
            "wait at least 12 hours; drain to a sanitary sewer; refill with "
            "clean safe water and flush. For untreated water with open "
            "connections, ask the health department before draining and "
            "cleaning."
        ),
    },
    "cdc-bleach-safety": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "How to Safely Clean and Sanitize with Bleach",
        "url": "https://www.cdc.gov/natural-disasters/safety/how-to-safely-clean-and-sanitize-with-bleach.html",
        "supports": (
            "Never mix bleach with ammonia or any other cleaner. Wear rubber "
            "or other non-porous gloves and eye protection, avoid breathing "
            "fumes, and open windows and doors for fresh air when using "
            "products indoors. Use regular unscented household bleach and "
            "follow the product instructions."
        ),
    },
    "cdc-laundry": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "When and How to Clean and Disinfect Your Home",
        "url": "https://www.cdc.gov/hygiene/cleaning/cleaning-your-home.html",
        "supports": (
            "Launder clothing, towels, linens and cloth toys with detergent "
            "and the warmest appropriate water setting, then dry items "
            "completely. It is safe to wash dirty laundry from a person who "
            "is sick with other people's items. Wash hands with soap and water "
            "for 20 seconds after cleaning."
        ),
    },
}

# Round-five through round-eleven tools may cite the older verified hazard
# sources too.
SOURCES: Dict[str, Dict[str, str]] = {}
SOURCES.update(_HAZARD_SOURCES)
SOURCES.update(FIELD_SOURCES)
SOURCES.update(ROUND7_SOURCES)
SOURCES.update(ROUND8_SOURCES)
SOURCES.update(ROUND8_LOCAL_SOURCES)
SOURCES.update(ROUND9_SOURCES)
SOURCES.update(ROUND10_SOURCES)
SOURCES.update(ROUND11_SOURCES)
SOURCES.update(ROUND13_SOURCES)


def source_record(source_id: str) -> Dict[str, str]:
    """Return one verified source record with provenance fields."""
    row = SOURCES[source_id]
    record = {
        "id": source_id,
        "publisher": row["publisher"],
        "title": row["title"],
        "url": row["url"],
        "supports": row["supports"],
    }
    return record


def source_records(source_ids: Sequence[str]) -> List[Dict[str, str]]:
    """Return unique verified sources in the order requested."""
    seen: List[str] = []
    out: List[Dict[str, str]] = []
    for source_id in source_ids:
        if source_id in seen:
            continue
        seen.append(source_id)
        out.append(source_record(source_id))
    return out


def format_safety_text(block: Any) -> str:
    """Format one safety block as plain lines shared by the field tools."""
    if not isinstance(block, Mapping) or not block.get("safe_procedure"):
        return ""
    lines: List[str] = []
    if block.get("why"):
        lines.append("Safety: " + str(block.get("why", "")))
    if block.get("recognize"):
        lines.append("Recognize: " + str(block.get("recognize", "")))
    lines.append("Safe procedure: " + str(block.get("safe_procedure", "")))
    lines.append("Stop and get help: " + str(block.get("stop_and_get_help", "")))
    for row in block.get("sources") or []:
        if isinstance(row, Mapping):
            lines.append(
                f"Source: {row.get('publisher', '')}, {row.get('title', '')} ({row.get('url', '')})"
            )
    return "\n".join(lines)


def source_line(source_ids: Sequence[str]) -> str:
    """One plain line for the first source in a list."""
    rows = source_records(source_ids)
    if not rows:
        return ""
    first = rows[0]
    return f"{first['publisher']}, {first['title']} ({first['url']})"


__all__ = [
    "FIELD_SOURCES",
    "OFFICIAL_HOSTS",
    "ROUND7_SOURCES",
    "ROUND8_LOCAL_SOURCES",
    "ROUND8_SOURCES",
    "ROUND9_SOURCES",
    "ROUND10_SOURCES",
    "ROUND11_SOURCES",
    "ROUND13_SOURCES",
    "SOURCES",
    "source_line",
    "source_record",
    "source_records",
]
