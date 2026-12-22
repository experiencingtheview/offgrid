"""Curated, offline source cards for the OffGrid learning center.

The cards point to official manuals, public agencies and standards bodies.
They are metadata only: OffGrid never fetches these pages at runtime and
never copies long passages.  Each card keeps its publisher, edition/date,
section hint, licence notes, attribution and review dates so the learner can
check the original source and so the local lesson bank stays honest.

Only public, top-level document or landing pages are listed here.  Local
rules, product manuals and regional emergency numbers still take priority;
``local_note`` says so plainly on every card.
"""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional

CHECKED_AT = "2026-12-21"
REVIEW_AT = "2027-06-21"

_PUBLIC_DOMAIN_US = (
    "U.S. federal government material is generally public domain in the "
    "United States (17 U.S.C. 105); check the page for third-party items, "
    "logos and images before reuse."
)
_ATTRIBUTION_US = "Credit the agency, title and URL. Do not imply endorsement."
_LOCAL_NOTE = (
    "Global or U.S. guidance. Check your local rules, product manual and "
    "emergency services before high-risk work."
)


def _card(
    ident: str,
    title: str,
    publisher: str,
    detail: str,
    url: str,
    section: str,
    license_text: str,
    attribution: str,
    *,
    edition: str = "Current online edition",
    local_note: str = _LOCAL_NOTE,
    topics: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return {
        "id": ident,
        "title": title,
        "publisher": publisher,
        "detail": detail,
        "url": url,
        "section": section,
        "edition": edition,
        "license": license_text,
        "attribution": attribution,
        "checked_at": CHECKED_AT,
        "review_at": REVIEW_AT,
        "local_note": local_note,
        "topics": list(topics or []),
    }


SOURCE_CARDS: List[Dict[str, Any]] = [
    _card(
        "python-tutorial",
        "The Python Tutorial",
        "Python Software Foundation",
        "Official language tutorial covering basics, functions, errors and modules.",
        "https://docs.python.org/3/tutorial/",
        "Chapters 1-9 (introduction through errors and exceptions)",
        "Python documentation is distributed under the Python Software Foundation "
        "License; documentation examples are usable with attribution. Check the "
        "page footer for the current copyright notice.",
        "Credit the Python Software Foundation and link to docs.python.org.",
        topics=["coding-first-steps", "coding-debugging", "coding-functions-tests"],
    ),
    _card(
        "pro-git",
        "Pro Git (2nd edition)",
        "Scott Chacon and Ben Straub (open book)",
        "Free book on version control, snapshots, branches and safe undo.",
        "https://git-scm.com/book/en/v2",
        "Chapters 1-3 (getting started, Git basics, branching)",
        "Creative Commons Attribution-NonCommercial-ShareAlike 3.0 Unported "
        "(CC BY-NC-SA 3.0). Personal study is fine; do not sell copied text.",
        "Credit Scott Chacon, Ben Straub and git-scm.com.",
        topics=["coding-version-control"],
    ),
    _card(
        "cisa-best-practices",
        "Cybersecurity Best Practices",
        "Cybersecurity and Infrastructure Security Agency (CISA)",
        "Plain guidance on updates, accounts, backups and safer defaults.",
        "https://www.cisa.gov/topics/cybersecurity-best-practices",
        "Topic landing page and linked guides",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["security-digital-privacy"],
    ),
    _card(
        "nist-csf",
        "NIST Cybersecurity Framework",
        "National Institute of Standards and Technology (NIST)",
        "Risk-management framework for governing, identifying and responding to cyber risk.",
        "https://www.nist.gov/cyberframework",
        "Framework overview and resource center",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["security-digital-privacy", "security-authorized-testing"],
    ),
    _card(
        "ready-plan",
        "Plan Ahead for Disasters",
        "Ready.gov (FEMA)",
        "Household emergency planning, contacts, meeting places and practice.",
        "https://www.ready.gov/plan",
        "Plan section",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["planning-emergency", "survival-priorities", "survival-signaling"],
    ),
    _card(
        "ready-kit",
        "Build a Kit",
        "Ready.gov (FEMA)",
        "Water, food, medicine, power and documents for a basic emergency kit.",
        "https://www.ready.gov/kit",
        "Kit section",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["planning-emergency", "food-pantry-planning", "survival-priorities"],
    ),
    _card(
        "cdc-preparedness",
        "Emergency Preparedness and Response",
        "Centers for Disease Control and Prevention (CDC)",
        "Public-health guidance for emergencies, evacuation and staying safe.",
        "https://emergency.cdc.gov/",
        "Emergency preparedness index",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["planning-emergency"],
    ),
    _card(
        "cdc-healthy-water",
        "Healthy Water",
        "Centers for Disease Control and Prevention (CDC)",
        "Drinking water, treatment and emergency water guidance.",
        "https://www.cdc.gov/healthywater/",
        "Drinking water and emergency water pages",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["water-purification"],
    ),
    _card(
        "epa-drinking-water",
        "Ground Water and Drinking Water",
        "U.S. Environmental Protection Agency (EPA)",
        "Public drinking-water rules, contaminants and local supplier information.",
        "https://www.epa.gov/ground-water-and-drinking-water",
        "Drinking water overview",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["water-purification", "agriculture-soil-basics"],
    ),
    _card(
        "who-water",
        "Water, Sanitation and Health",
        "World Health Organization (WHO)",
        "Global guidance on safe drinking water and sanitation.",
        "https://www.who.int/teams/environment-climate-change-and-health/water-sanitation-and-health",
        "Water, sanitation and health team page",
        "CC BY-NC-SA 3.0 IGO for most WHO content; check each page's "
        "copyright notice before reuse.",
        "Credit the World Health Organization and link to the original page.",
        topics=["water-purification"],
    ),
    _card(
        "nws-safety",
        "Weather Safety",
        "National Weather Service (NOAA/NWS)",
        "Preparedness and safety pages for floods, storms, heat, cold and lightning.",
        "https://www.weather.gov/safety/",
        "Safety topic index",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["weather-reading", "survival-shelter", "survival-priorities"],
    ),
    _card(
        "noaa-jetstream",
        "JetStream Online School for Weather",
        "National Oceanic and Atmospheric Administration (NOAA)",
        "Atmosphere, clouds, fronts and pressure basics for reading forecasts.",
        "https://www.noaa.gov/jetstream",
        "Weather education modules",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["weather-reading"],
    ),
    _card(
        "ready-shelter",
        "Shelter",
        "Ready.gov (FEMA)",
        "Sheltering at home or elsewhere and protecting against weather extremes.",
        "https://www.ready.gov/shelter",
        "Shelter section",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["survival-shelter", "survival-priorities"],
    ),
    _card(
        "usfa-prevention",
        "Fire Prevention and Community Risk Reduction",
        "U.S. Fire Administration (FEMA)",
        "Home fire prevention, alarms, escape planning and cooking safety.",
        "https://www.usfa.fema.gov/prevention/",
        "Fire prevention landing page",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["fire-safety"],
    ),
    _card(
        "nfpa-home",
        "Home Fire Safety",
        "National Fire Protection Association (NFPA)",
        "Codes, standards and public home fire-safety tips.",
        "https://www.nfpa.org/en/education-and-research/home-fire-safety",
        "Home fire safety education section",
        "NFPA site text and codes are copyrighted by NFPA; reuse by permission "
        "or write the idea in your own words with credit.",
        "Credit NFPA and link to nfpa.org.",
        topics=["fire-safety"],
    ),
    _card(
        "cpsc-co",
        "Carbon Monoxide Safety",
        "U.S. Consumer Product Safety Commission (CPSC)",
        "Generator, heater and carbon-monoxide safety alerts and recalls.",
        "https://www.cpsc.gov/Safety-Education/Safety-Education-Centers/Carbon-Monoxide-Information-Center",
        "Carbon Monoxide Information Center",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["fire-safety", "survival-shelter", "mechanical-tool-safety"],
    ),
    _card(
        "medlineplus-first-aid",
        "First Aid",
        "MedlinePlus (U.S. National Library of Medicine)",
        "Plain-language first-aid topics and links to vetted health organizations.",
        "https://medlineplus.gov/firstaid.html",
        "First aid topic page",
        "MedlinePlus mixes U.S. government public-domain pages with copyrighted "
        "third-party links and images; reuse only OffGrid's own wording or check "
        "each linked item.",
        "Credit MedlinePlus and the original linked organization.",
        local_note=(
            "General first-aid education only, not diagnosis or treatment. "
            "Call local emergency services for a real emergency and follow "
            "local public-health guidance."
        ),
        topics=["first-aid-basics"],
    ),
    _card(
        "redcross-prepare",
        "Prepare for Emergencies",
        "American Red Cross",
        "Emergency preparedness, first aid and household safety resources.",
        "https://www.redcross.org/get-help/how-to-prepare-for-emergencies.html",
        "Preparedness resources",
        "Red Cross text, logos and images are copyrighted; link to the page and "
        "use OffGrid's own summary with credit.",
        "Credit the American Red Cross and link to the page.",
        local_note=(
            "General education only. For a real emergency call your local "
            "emergency number and follow local instructions."
        ),
        topics=["first-aid-basics", "planning-emergency"],
    ),
    _card(
        "nhs-first-aid",
        "First Aid",
        "National Health Service (UK)",
        "Plain-language first-aid advice pages from a public health service.",
        "https://www.nhs.uk/conditions/first-aid/",
        "First aid conditions pages",
        "NHS website content is generally available under the Open Government "
        "Licence v3.0 with conditions; credit NHS and link to the page.",
        "Credit NHS and link to nhs.uk. Do not use NHS logos.",
        local_note=(
            "UK guidance. Check your local emergency number and public-health "
            "advice before acting."
        ),
        topics=["first-aid-basics"],
    ),
    _card(
        "osha-electrical",
        "Electrical Safety",
        "Occupational Safety and Health Administration (OSHA)",
        "Electrical hazards, lockout, safe work practices and training duties.",
        "https://www.osha.gov/electrical",
        "Electrical safety overview and standards",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "Workplace safety guidance. Mains and fixed wiring need a qualified "
            "electrician and local permits; OffGrid lessons stay at low-voltage "
            "principles and safe boundaries."
        ),
        topics=["electrical-safety", "electrical-multimeter"],
    ),
    _card(
        "doe-energy-saver",
        "Energy Saver",
        "U.S. Department of Energy (DOE)",
        "Practical guides for saving energy, batteries, solar and home power.",
        "https://www.energy.gov/energysaver/",
        "Energy Saver guides",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=[
            "energy-battery-basics",
            "energy-solar-basics",
            "electrical-safety",
            "repair-decision",
        ],
    ),
    _card(
        "nrel-solar",
        "Solar Energy Basics",
        "National Renewable Energy Laboratory (NREL)",
        "Solar energy basics, photovoltaic technology and passive solar overview.",
        "https://www.nrel.gov/research/re-solar.html",
        "Solar energy basics overview",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["energy-solar-basics"],
    ),
    _card(
        "osha-hand-tools",
        "Hand and Power Tools",
        "Occupational Safety and Health Administration (OSHA)",
        "Inspection, guarding, eye protection and safe use of common tools.",
        "https://www.osha.gov/hand-power-tools",
        "Hand and power tools safety guide",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=[
            "mechanical-tool-safety",
            "mechanical-fasteners",
            "toolcraft-care",
            "scavenging-safe-salvage",
        ],
    ),
    _card(
        "nhtsa-bicycles",
        "Bicycle Safety",
        "National Highway Traffic Safety Administration (NHTSA)",
        "Bicycle checks, helmets, visibility and traffic safety.",
        "https://www.nhtsa.gov/road-safety/bicycle-safety",
        "Bicycle safety section",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. road-safety guidance. Check local riding laws and use a "
            "qualified bicycle mechanic for brakes, frames or damaged parts."
        ),
        topics=["mechanical-bicycle"],
    ),
    _card(
        "cdc-niosh",
        "National Institute for Occupational Safety and Health (NIOSH)",
        "Centers for Disease Control and Prevention (CDC)",
        "Workplace hazard reviews, respirators, protective gear and controls.",
        "https://www.cdc.gov/niosh/",
        "Workplace safety and prevention resources",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=[
            "scavenging-safe-salvage",
            "scavenging-material-sorting",
            "mechanical-tool-safety",
            "agriculture-composting",
        ],
    ),
    _card(
        "epa-recycling",
        "Recycling and Composting",
        "U.S. Environmental Protection Agency (EPA)",
        "Reducing waste, safe handling and composting basics.",
        "https://www.epa.gov/recycle",
        "Reduce, reuse, recycle and compost pages",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=[
            "scavenging-material-sorting",
            "agriculture-composting",
            "agriculture-soil-basics",
            "textiles-mending",
        ],
    ),
    _card(
        "usda-nal",
        "Vegetable Gardening",
        "U.S. Department of Agriculture (USDA)",
        "Planning, soil preparation, seed starting and garden care guides.",
        "https://www.nal.usda.gov/plant-production-gardening/vegetable-gardening",
        "Vegetable gardening guide",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. agricultural guidance. Check local extension services, "
            "seed labels and regional growing rules."
        ),
        topics=[
            "agriculture-soil-basics",
            "agriculture-seed-starting",
            "agriculture-composting",
            "agriculture-crop-rotation",
        ],
    ),
    _card(
        "usda-ars",
        "Soil and Air Research Program",
        "U.S. Department of Agriculture (USDA)",
        "Soil health, crop research and practical growing science.",
        "https://www.ars.usda.gov/natural-resources-and-sustainable-agricultural-systems/soil-and-air/",
        "ARS National Program 212: Soil and Air",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=[
            "agriculture-soil-basics",
            "agriculture-seed-starting",
            "agriculture-crop-rotation",
        ],
    ),
    _card(
        "fsis-food-safety",
        "Food Safety",
        "Food Safety and Inspection Service (USDA)",
        "Safe handling, cooking, chilling and preserving food at home.",
        "https://www.fsis.usda.gov/food-safety",
        "Food safety basics and home preservation pages",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. food-safety guidance. For canning, curing or low-acid foods, "
            "use a tested local recipe and current extension guidance."
        ),
        topics=["food-preservation", "food-pantry-planning"],
    ),
    _card(
        "fda-food",
        "Food",
        "U.S. Food and Drug Administration (FDA)",
        "Food safety, storage, labels and emergency food guidance.",
        "https://www.fda.gov/food",
        "Food topic landing page",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. guidance. Check local food rules and use tested processing "
            "methods for preservation."
        ),
        topics=["food-preservation", "food-pantry-planning"],
    ),
    _card(
        "cdc-food-safety",
        "Food Safety",
        "Centers for Disease Control and Prevention (CDC)",
        "Foodborne illness prevention and safe food handling.",
        "https://www.cdc.gov/food-safety/",
        "Food safety index",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["food-preservation", "food-pantry-planning"],
    ),
    _card(
        "usgs-maps",
        "Maps and Mapping Resources",
        "U.S. Geological Survey (USGS)",
        "Topographic maps, coordinates, elevation and map-reading resources.",
        "https://www.usgs.gov/programs/national-geospatial-program/maps",
        "National Geospatial Program maps",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["navigation-map-compass"],
    ),
    _card(
        "nps-navigation",
        "Ten Essentials: Navigation and Trip Planning",
        "National Park Service (NPS)",
        "Navigation tools, map and compass planning, and outdoor trip basics.",
        "https://www.nps.gov/articles/10essentials.htm",
        "Navigation section of the Ten Essentials",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "Outdoor safety guidance. Carry a local map and tell someone your "
            "plan; never rely on a single tool."
        ),
        topics=["navigation-map-compass", "survival-signaling"],
    ),
    _card(
        "fcc-radio",
        "Emergency Communications",
        "Federal Communications Commission (FCC)",
        "Emergency alerting, public-safety communications and 911 resources.",
        "https://www.fcc.gov/general/emergency-communications",
        "Emergency communications and alerting guides",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. radio rules. Check local licensing, frequencies and emergency "
            "contacts before transmitting."
        ),
        topics=["radio-basics"],
    ),
    _card(
        "arrl-emergency",
        "Amateur Radio Emergency Communication",
        "American Radio Relay League (ARRL)",
        "Emergency nets, operating basics and public-service radio practice.",
        "https://www.arrl.org/amateur-radio-emergency-communication",
        "Emergency communications and operating resources",
        "ARRL text and images are copyrighted; link to the page and write "
        "OffGrid's own summary with credit.",
        "Credit ARRL and link to arrl.org.",
        local_note=(
            "U.S.-focused amateur-radio guidance. Follow local licensing rules "
            "and listen before transmitting."
        ),
        topics=["radio-basics"],
    ),
    _card(
        "nwr-weather-radio",
        "NOAA Weather Radio",
        "National Weather Service (NOAA/NWS)",
        "Weather-radio broadcasts, alert coverage and receiving basics.",
        "https://www.weather.gov/nwr/",
        "Weather radio page",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["radio-basics", "weather-reading"],
    ),
    _card(
        "usda-aphis",
        "Animal Care and Welfare",
        "Animal and Plant Health Inspection Service (USDA)",
        "Humane care, animal health and disaster planning resources.",
        "https://www.aphis.usda.gov/animal-care",
        "Animal Care program",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "General animal-care guidance. Check local rules and contact a local "
            "veterinarian for illness, injury or medicine questions."
        ),
        topics=["animal-care-basics"],
    ),
    _card(
        "avma-pet-care",
        "Resources for Pet Owners",
        "American Veterinary Medical Association (AVMA)",
        "Pet care, first aid, preventive care and when to call your vet.",
        "https://www.avma.org/resources-tools/pet-owners",
        "Pet owner resources",
        "AVMA text and images are copyrighted; link to the page and use "
        "OffGrid's own summary with credit.",
        "Credit AVMA and link to avma.org.",
        local_note=(
            "General education only. Check local rules and contact a local "
            "veterinarian for diagnosis, medicine or an emergency."
        ),
        topics=["animal-care-basics"],
    ),
    _card(
        "cdc-healthy-pets",
        "Healthy Pets, Healthy People",
        "Centers for Disease Control and Prevention (CDC)",
        "Hygiene, disease prevention and safe animal contact at home.",
        "https://www.cdc.gov/healthypets/",
        "Healthy pets index",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        topics=["animal-care-basics"],
    ),
    _card(
        "extension-cooperative",
        "Find Cooperative Extension in Your State",
        "Extension Foundation (cooperative extension system)",
        "Local university extension guides for gardening, food, animals and repair.",
        "https://extension.org/find-cooperative-extension-in-your-state/",
        "State extension directory",
        "Extension articles are usually copyrighted by their universities; "
        "link to the page and credit the university or extension author.",
        "Credit the university extension service and link to the page.",
        local_note=(
            "Find your local extension office for region-specific advice, "
            "tested recipes and local rules."
        ),
        topics=[
            "agriculture-soil-basics",
            "agriculture-seed-starting",
            "agriculture-composting",
            "agriculture-crop-rotation",
            "food-preservation",
            "animal-care-basics",
            "textiles-mending",
            "repair-decision",
        ],
    ),
]

# The registry is keyed by topic id for fast, deterministic lookup.
SOURCE_BY_TOPIC: Dict[str, List[Dict[str, Any]]] = {}
SOURCE_BY_ID: Dict[str, Dict[str, Any]] = {}
for _entry in SOURCE_CARDS:
    SOURCE_BY_ID[_entry["id"]] = _entry
    for _topic_id in _entry["topics"]:
        bucket = SOURCE_BY_TOPIC.setdefault(_topic_id, [])
        if _entry not in bucket:
            bucket.append(_entry)


def _strip_topic_list(card: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy of a card without the internal topic mapping."""
    out = copy.deepcopy(card)
    out.pop("topics", None)
    return out


def sources_for_topic(topic_id: Optional[str]) -> List[Dict[str, Any]]:
    """Return source cards for one starter topic id, with safe copies."""
    ident = str(topic_id or "").strip()
    cards = SOURCE_BY_TOPIC.get(ident) or []
    if not cards:
        return []
    # Cap at three cards per topic so every lesson stays easy to read.
    return [_strip_topic_list(card) for card in cards[:3]]


def all_source_cards() -> List[Dict[str, Any]]:
    """Return every curated source card for catalog and test inspection."""
    return [_strip_topic_list(card) for card in SOURCE_CARDS]


GLOSSARY: List[Dict[str, str]] = [
    {"term": "stop rule", "definition": "A limit you set before you start: pause and get qualified help when you reach it."},
    {"term": "backfeeding", "definition": "Power flowing the wrong way into a circuit or grid. Do not backfeed the grid; it can shock workers and damage equipment."},
    {"term": "contamination", "definition": "Harmful germs, chemicals or dirt in water, food, soil or a wound."},
    {"term": "disinfection", "definition": "Killing most germs on a clean surface or in clear water; it does not remove dirt."},
    {"term": "filtration", "definition": "Passing water or air through a material to remove particles; it may not remove germs or chemicals."},
    {"term": "pasteurization", "definition": "Heating a liquid or food to a tested time and temperature to reduce harmful germs."},
    {"term": "sanitation", "definition": "Keeping tools, hands and surfaces clean to reduce the spread of germs."},
    {"term": "torque", "definition": "The turning force on a fastener; too little can loosen and too much can strip or break it."},
    {"term": "thread", "definition": "A thin strand used for sewing, or the spiral ridge on a screw or bolt."},
    {"term": "voltage", "definition": "Electrical pressure that pushes current through a circuit."},
    {"term": "current", "definition": "The flow of electric charge, measured in amperes (amps)."},
    {"term": "resistance", "definition": "How strongly a material opposes electrical current, measured in ohms."},
    {"term": "multimeter", "definition": "A meter that measures voltage, current or resistance; select the right range and category first."},
    {"term": "fuse", "definition": "A replaceable safety part that melts and opens a circuit when current is too high."},
    {"term": "low-voltage", "definition": "A circuit with a small voltage, such as a battery or USB project; it still needs correct wiring and fuses."},
    {"term": "nitrogen-fixing", "definition": "Plants such as beans and peas that work with soil microbes to add usable nitrogen."},
    {"term": "crop rotation", "definition": "Changing which plant family grows in a bed each season to reduce pests and balance soil."},
    {"term": "compost", "definition": "Decayed plant material used to improve soil; it needs the right mix, moisture and air."},
    {"term": "mulch", "definition": "A layer on the soil surface that slows evaporation, reduces weeds and protects soil."},
    {"term": "drainage", "definition": "How quickly water moves through soil or away from a site."},
    {"term": "pollinator", "definition": "An animal, often an insect, that moves pollen between flowers."},
    {"term": "germination", "definition": "The stage when a seed starts to grow roots and a shoot."},
    {"term": "moisture", "definition": "The amount of water in soil, air or a material."},
    {"term": "greens and browns", "definition": "Compost inputs: fresh plant material (greens) and dry leaves or cardboard (browns)."},
    {"term": "botulism", "definition": "A serious illness caused by toxin from bacteria that can grow in low-acid, low-oxygen food; use tested recipes."},
    {"term": "water bath", "definition": "A canning method for tested high-acid foods only; low-acid foods need pressure canning."},
    {"term": "pressure canning", "definition": "A tested canning method for low-acid foods that reaches higher temperatures."},
    {"term": "reproduce", "definition": "Make the same problem happen again on purpose with one small input."},
    {"term": "regression test", "definition": "A small test kept so an old bug stays fixed."},
    {"term": "input", "definition": "The data or action a program receives."},
    {"term": "output", "definition": "The result a program shows, saves or returns."},
    {"term": "function", "definition": "A named block of code that takes inputs and returns a result."},
    {"term": "edge case", "definition": "An unusual but valid input, such as zero, empty or a very large value."},
    {"term": "commit", "definition": "A saved version in version control with its own history and message."},
    {"term": "diff", "definition": "The line-by-line change between two versions of a file."},
    {"term": "backup", "definition": "A separate copy you can restore from; test it before you need it."},
    {"term": "authorization", "definition": "Clear written permission to test a specific system within agreed limits."},
    {"term": "scope", "definition": "The exact systems, times and actions allowed within a test or project."},
    {"term": "evacuate", "definition": "Leave a dangerous place by a safe route and follow local officials."},
    {"term": "shelter in place", "definition": "Stay inside a safe building and seal or close it only when officials say to."},
    {"term": "carbon monoxide", "definition": "An invisible, odorless gas from burning fuel that can kill; never run generators or grills indoors."},
    {"term": "clearance", "definition": "Open space kept around a heater, stove or flame to prevent nearby items from catching fire."},
    {"term": "ventilation", "definition": "Fresh air movement that removes smoke, moisture or fumes."},
    {"term": "compass bearing", "definition": "The direction to a landmark measured in degrees from north."},
    {"term": "topographic map", "definition": "A map whose contour lines show hills, valleys and elevation."},
    {"term": "forecast", "definition": "An official prediction from a weather service, with warnings and confidence."},
    {"term": "barometric pressure", "definition": "Air pressure; a falling trend often goes with approaching bad weather."},
    {"term": "signal", "definition": "A clear sign that helps others find or hear you, such as bright cloth, a whistle or a light."},
    {"term": "shelter", "definition": "A dry place that protects you from wind, rain, cold or heat and has fresh air."},
    {"term": "insulation", "definition": "A layer that slows heat loss or heat gain, such as dry clothing, bedding or a mat on the ground."},
    {"term": "emergency plan", "definition": "A written list of contacts, meeting places, needs and first steps for an emergency."},
    {"term": "emergency number", "definition": "The phone number for local emergency services; save it and check it works where you live."},
    {"term": "fire extinguisher", "definition": "A tested device for small fires only when you know how to use it and have a clear exit."},
    {"term": "direct pressure", "definition": "Pressing firmly on a bleeding wound with a clean cloth and your hand to stop the bleeding."},
    {"term": "salvage", "definition": "Useful material or parts recovered from waste; check condition and safety before reuse."},
    {"term": "sorting", "definition": "Grouping recovered items by material, condition and safe use."},
    {"term": "personal protective equipment (PPE)", "definition": "Gloves, eye protection, hearing protection or a mask worn to lower a specific risk."},
    {"term": "guarding", "definition": "A physical cover or shield that keeps hands away from moving or sharp parts."},
    {"term": "pre-ride check", "definition": "A quick check of brakes, tyres, chain, bolts and lights before you ride."},
    {"term": "short circuit", "definition": "An unintended low-resistance path that lets too much current flow and can cause heat or fire."},
    {"term": "energy budget", "definition": "An estimate of the energy you need each day and where it will come from."},
    {"term": "photovoltaic", "definition": "A panel or cell that turns sunlight directly into electricity."},
    {"term": "first in, first out", "definition": "Using the oldest food or supplies first so nothing sits too long."},
    {"term": "declination", "definition": "The angle between magnetic north on a compass and true north on a map."},
    {"term": "call sign", "definition": "The identifier a radio operator uses on the air."},
    {"term": "net", "definition": "A scheduled radio check-in where operators share information in a set order."},
    {"term": "rust", "definition": "Iron oxide that weakens metal; keep tools dry and lightly oiled to slow it."},
    {"term": "lubricant", "definition": "Oil, grease or wax that reduces friction and helps slow rust."},
    {"term": "clean water", "definition": "Water that is safe to drink; clear water can still carry germs."},
    {"term": "biosecurity", "definition": "Steps that stop germs or pests from spreading between animals, people and places."},
    {"term": "patch", "definition": "A piece of fabric sewn over a hole or weak spot."},
    {"term": "seam", "definition": "The line where two pieces of fabric are joined."},
    {"term": "front", "definition": "The boundary between two air masses; a passing front can change wind, clouds and temperature."},
    {"term": "troubleshooting", "definition": "Finding a failed part by checking one likely cause at a time."},
    {"term": "spare part", "definition": "A known-good replacement part kept ready for a repair."},
    {"term": "encryption", "definition": "Scrambling data so only someone with the key can read it."},
    {"term": "two-factor authentication", "definition": "A sign-in check that uses two different proofs, such as a password and a one-time code."},
    {"term": "vulnerability", "definition": "A weakness that could let someone bypass protection; report it and do not use it beyond scope."},
]

GLOSSARY_BY_TERM: Dict[str, Dict[str, str]] = {
    entry["term"].casefold(): entry for entry in GLOSSARY
}

# Curated starter glossary per topic.  Each list uses term labels above so a
# topic never gets a word that only matched by accident (for example
# "current" from "current guidance" in a food lesson).
TOPIC_GLOSSARY: Dict[str, List[str]] = {
    "coding-first-steps": ["input", "output", "edge case"],
    "coding-debugging": ["reproduce", "regression test", "diff"],
    "coding-functions-tests": ["function", "edge case", "regression test"],
    "coding-version-control": ["commit", "diff", "backup"],
    "survival-priorities": ["stop rule", "evacuate", "shelter in place"],
    "survival-signaling": ["signal", "stop rule", "emergency number"],
    "water-purification": ["filtration", "disinfection", "contamination"],
    "survival-shelter": ["shelter", "insulation", "carbon monoxide", "ventilation"],
    "fire-safety": ["clearance", "carbon monoxide", "ventilation", "fire extinguisher"],
    "first-aid-basics": ["direct pressure", "emergency number", "stop rule"],
    "scavenging-safe-salvage": ["salvage", "personal protective equipment (PPE)", "contamination"],
    "scavenging-material-sorting": ["salvage", "sorting", "contamination"],
    "mechanical-tool-safety": ["personal protective equipment (PPE)", "guarding", "torque"],
    "mechanical-bicycle": ["pre-ride check", "torque", "thread"],
    "mechanical-fasteners": ["thread", "torque"],
    "electrical-safety": ["voltage", "current", "backfeeding"],
    "electrical-multimeter": ["multimeter", "voltage", "resistance"],
    "energy-battery-basics": ["voltage", "current", "fuse", "short circuit"],
    "energy-solar-basics": ["energy budget", "photovoltaic", "voltage"],
    "agriculture-soil-basics": ["drainage", "compost", "mulch"],
    "agriculture-seed-starting": ["germination", "moisture", "drainage"],
    "agriculture-composting": ["greens and browns", "compost", "moisture"],
    "agriculture-crop-rotation": ["crop rotation", "nitrogen-fixing", "pollinator"],
    "food-preservation": ["botulism", "water bath", "pressure canning", "sanitation"],
    "food-pantry-planning": ["first in, first out", "sanitation", "contamination"],
    "navigation-map-compass": ["compass bearing", "topographic map", "declination"],
    "radio-basics": ["call sign", "net", "emergency number"],
    "toolcraft-care": ["rust", "lubricant", "torque"],
    "animal-care-basics": ["clean water", "biosecurity", "contamination"],
    "textiles-mending": ["thread", "patch", "seam"],
    "weather-reading": ["forecast", "barometric pressure", "front"],
    "repair-decision": ["troubleshooting", "spare part", "fuse"],
    "security-digital-privacy": ["encryption", "two-factor authentication", "backup"],
    "security-authorized-testing": ["authorization", "scope", "vulnerability"],
    "planning-emergency": ["emergency plan", "evacuate", "shelter in place", "emergency number"],
}


def glossary_for(topic: Dict[str, Any], extra_text: str = "", limit: int = 6) -> List[Dict[str, str]]:
    """Return plain-language terms chosen for this topic, without false matches."""
    topic = topic if isinstance(topic, dict) else {}
    title = str(topic.get("title") or "Topic").strip()
    found: List[Dict[str, str]] = []
    seen = set()
    for label in TOPIC_GLOSSARY.get(str(topic.get("id") or "")) or []:
        entry = GLOSSARY_BY_TERM.get(label.casefold())
        if entry and entry["term"] not in seen:
            seen.add(entry["term"])
            found.append(dict(entry))
        if len(found) >= limit:
            break
    if len(found) < 2:
        haystack = " ".join(
            [
                title,
                str(topic.get("summary") or ""),
                str(topic.get("why") or ""),
                " ".join(str(item) for item in topic.get("keywords") or []),
                str(extra_text or ""),
            ]
        ).lower()
        for entry in GLOSSARY:
            term = entry["term"]
            if term in seen:
                continue
            pattern = r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])"
            if re.search(pattern, haystack):
                seen.add(term)
                found.append(dict(entry))
            if len(found) >= max(1, limit):
                break
    if len(found) < 2:
        summary = str(topic.get("summary") or "").strip() or str(topic.get("why") or "").strip()
        if summary and title.casefold() not in seen:
            found.append({"term": title, "definition": summary[:220]})
    if len(found) < 2:
        fallback = GLOSSARY_BY_TERM["stop rule"]
        if fallback["term"] not in seen:
            found.append(dict(fallback))
    return found[:limit]


def source_summary_for_topic(topic: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return curated source cards for any topic, including custom topics."""
    if not isinstance(topic, dict):
        return []
    if topic.get("custom"):
        title = str(topic.get("title") or "this topic").strip()[:100]
        return [
            {
                "id": "offgrid-practice-scaffold",
                "title": "OffGrid practice scaffold",
                "publisher": "OffGrid local learning center",
                "detail": f"Safe generic practice task for: {title}",
                "url": "",
                "section": "Generated offline scaffold",
                "edition": "Local",
                "license": "Original OffGrid learning scaffold. No third-party text is copied.",
                "attribution": "OffGrid local learning center.",
                "checked_at": CHECKED_AT,
                "review_at": REVIEW_AT,
                "local_note": (
                    "No verified manual is mapped to this custom topic yet. Use a "
                    "local manual or qualified expert before high-risk work."
                ),
            }
        ]
    return sources_for_topic(str(topic.get("id") or ""))


def attach_topics(mapping: Dict[str, List[str]]) -> None:
    """Attach added topic ids to existing verified source cards."""
    for card_id, topic_ids in (mapping or {}).items():
        card = SOURCE_BY_ID.get(str(card_id))
        if card is None:
            continue
        for topic_id in topic_ids or []:
            ident = str(topic_id or "").strip()
            if not ident:
                continue
            if ident not in card["topics"]:
                card["topics"].append(ident)
            bucket = SOURCE_BY_TOPIC.setdefault(ident, [])
            if card not in bucket:
                bucket.append(card)


def attach_glossary(
    terms: List[Dict[str, str]],
    topic_glossary: Dict[str, List[str]],
) -> None:
    """Add extra glossary terms and per-topic term maps from curriculum data."""
    known = {entry["term"].casefold() for entry in GLOSSARY}
    for raw in terms or []:
        term = str((raw or {}).get("term") or "").strip()
        definition = str((raw or {}).get("definition") or "").strip()
        if not term or not definition or term.casefold() in known:
            continue
        entry = {"term": term, "definition": definition}
        GLOSSARY.append(entry)
        GLOSSARY_BY_TERM[term.casefold()] = entry
        known.add(term.casefold())
    for topic_id, labels in (topic_glossary or {}).items():
        clean = [str(label).strip() for label in (labels or []) if str(label).strip()]
        if clean:
            TOPIC_GLOSSARY[str(topic_id)] = clean
