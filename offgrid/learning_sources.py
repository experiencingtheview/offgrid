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


def _infer_region(publisher: str, url: str) -> str:
    """Infer a broad region label for a source card."""
    text = f"{publisher} {url}".lower()
    uk_markers = (
        "uk ", "(uk)", "gov.uk", "nhs", "met office", "royal horticultural",
        "health and safety executive", "national cyber security centre",
        "food standards agency", "department for transport", "home office",
        "ofcom", "extension foundation" if False else "",
    )
    if any(marker and marker in text for marker in uk_markers):
        return "United Kingdom"
    if "wrap.org" in text or "recyclenow.com" in text or "lovefoodhatewaste" in text:
        return "United Kingdom"
    if "mountain.rescue.org.uk" in text:
        return "United Kingdom"
    if any(
        marker in text
        for marker in (
            "ordnancesurvey",
            "ordnance survey",
            "thebmc",
            "british mountaineering council",
            "ramblers",
            "oxfam",
            "restartproject",
            "restart project",
            "nhsinform",
            "recycleyourelectricals",
            "recycle your electricals",
        )
    ):
        return "United Kingdom"
    if "gardenorganic" in text or "garden organic" in text:
        return "United Kingdom"
    if "energysavingtrust" in text or "energy saving trust" in text:
        return "United Kingdom"
    if "australia" in text or ".gov.au" in text or "rfs.nsw" in text:
        return "Australia"
    if "world health organization" in text or "who.int" in text:
        return "Global"
    if "python software foundation" in text or "git-scm.com" in text:
        return "Global"
    return "U.S."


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
    region: Optional[str] = None,
) -> Dict[str, Any]:
    resolved_region = region or _infer_region(publisher, url)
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
        "region": resolved_region,
        "us_only": resolved_region == "U.S.",
        "region_label": "U.S.-only" if resolved_region == "U.S." else resolved_region,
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
        topics=[
            "planning-emergency",
            "survival-priorities",
            "survival-group-drill",
            "survival-kits-and-checklists",
            "survival-study-capstone",
        ],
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
        topics=["water-purification", "water-source-emergency-plan"],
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
        "Emergency alerting, public-safety communications and 911 (U.S.) resources.",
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
    _card(
        "osu-rule-of-threes",
        "Rule of 3's",
        "Oregon State University Emergency Management",
        "A one-page poster ranking survival priorities, from seconds without blood to weeks without food.",
        "https://emergency.oregonstate.edu/sites/emergency.oregonstate.edu/files/12-15_rule_of_3s-portrait.pdf",
        "Rule of 3's poster",
        "Oregon State University material is copyrighted; link to the page and "
        "summarize the idea in OffGrid's own words with credit.",
        "Credit Oregon State University Emergency Management and link to the source.",
        local_note=(
            "U.S. university guidance and a memory aid only. Check local "
            "emergency-management advice and emergency numbers."
        ),
        topics=[],
    ),
    _card(
        "usaf-rule-of-threes",
        "Rule of Threes",
        "U.S. Air Force Arctic Survival School (AETC)",
        "Survival fact sheet on the rule of threes: shelter, water and food priorities.",
        "https://www.torch.aetc.af.mil/About/Fact-Sheets/Display/Article/364742/rule-of-threes",
        "Fact sheet: Rule of Threes",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. military survival training guidance. Published numbers are "
            "rough guideposts; check local conditions and emergency services."
        ),
        topics=[],
    ),
    _card(
        "smokey-campfire",
        "Campfire Safety",
        "Ad Council and US Forest Service (Smokey Bear)",
        "How to pick a campfire site, keep it clear and put it out cold.",
        "https://smokeybear.com/en/prevention-how-tos/campfire-safety",
        "Campfire safety",
        "Smokey Bear campaign material is copyrighted; link to the page and "
        "write OffGrid's own summary with credit.",
        "Credit Smokey Bear, the Ad Council and US Forest Service; link to smokeybear.com.",
        local_note=(
            "U.S. wildfire-prevention guidance. Check local burn bans and "
            "campground fire rules before lighting any fire."
        ),
        topics=[],
    ),
    _card(
        "lnt-waste",
        "Dispose of Waste Properly",
        "Leave No Trace Center for Outdoor Ethics",
        "Cathole depth and distance, packing out trash and keeping water clean.",
        "https://lnt.org/why/7-principles/dispose-of-waste-properly/",
        "Principle 3: Dispose of Waste Properly",
        "Leave No Trace text and images are copyrighted; link to the page and "
        "write OffGrid's own summary with credit.",
        "Credit Leave No Trace and link to lnt.org.",
        local_note=(
            "Outdoor ethics guidance. Follow local land-manager rules, which "
            "may require packing out all waste in some areas."
        ),
        topics=[],
    ),
    _card(
        "perc-propane",
        "Important Propane Safety Information",
        "Propane Education & Research Council (PERC)",
        "Propane leak warning signs and safe response steps.",
        "https://propane.com/safety/important-propane-safety-information",
        "Propane safety",
        "PERC material is copyrighted; link to the page and write OffGrid's "
        "own summary with credit.",
        "Credit PERC and link to propane.com.",
        local_note=(
            "U.S. propane-industry safety guidance. Follow your local supplier's "
            "instructions and local emergency procedures."
        ),
        topics=[],
    ),
    _card(
        "fema-winter",
        "3 Ways to Stay Safe and Warm in Winter",
        "Federal Emergency Management Agency (FEMA)",
        "Winter layering, home heating safety and cold-weather readiness.",
        "https://www.fema.gov/blog/3-ways-stay-safe-and-warm-winter",
        "Winter safety blog",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Check local winter weather warnings and "
            "emergency services."
        ),
        topics=[],
    ),
    _card(
        "fs-lost",
        "If You Get Lost",
        "USDA Forest Service",
        "What to do when lost: stop, think, stay put when safe and signal.",
        "https://www.fs.usda.gov/visit/know-before-you-go/if-you-get-lost",
        "Know Before You Go: If You Get Lost",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. forest guidance. Check local trail rules, maps and emergency "
            "numbers before you go."
        ),
        topics=[],
    ),
    _card(
        "msu-foraging",
        "Forage for Wild Edible Plants with Care for Unique Foods",
        "Mississippi State University Extension Service",
        "Why wild edible plants need expert identification and caution with look-alikes.",
        "https://extension.msstate.edu/news/feature-story/2026/forage-wild-edible-plants-care-for-unique-foods",
        "Extension feature story on foraging",
        "Extension articles are copyrighted by the university; link to the page "
        "and credit the university and author.",
        "Credit Mississippi State University Extension Service and link to the page.",
        local_note=(
            "Regional U.S. extension guidance. Check local extension experts and "
            "never eat wild food without certain identification."
        ),
        topics=[],
    ),
    _card(
        "ready-car",
        "Car Safety",
        "Ready.gov (FEMA)",
        "Vehicle emergency kit and what to do when stranded or broken down.",
        "https://www.ready.gov/car",
        "Car safety",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Check local road, weather and emergency "
            "rules before travel."
        ),
        topics=[],
    ),
    _card(
        "epa-recycling-right",
        "What You Can Do to Improve the Recycling Rate",
        "U.S. Environmental Protection Agency (EPA)",
        "Recycling-right habits: check local rules, keep items clean and dry, keep tanglers out.",
        "https://www.epa.gov/circulareconomy/what-you-can-do-improve-recycling-rate",
        "Recycling right tips",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Local recycling programs set their own "
            "accepted list, so check local rules first."
        ),
        topics=[],
    ),
    _card(
        "epa-waste-hierarchy",
        "Sustainable Materials Management: Non-Hazardous Materials and Waste Management Hierarchy",
        "U.S. Environmental Protection Agency (EPA)",
        "The waste hierarchy: reduce and reuse first, then recycle and compost, then disposal.",
        "https://www.epa.gov/smm/sustainable-materials-management-non-hazardous-materials-and-waste-management-hierarchy",
        "Waste management hierarchy",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Follow local recycling and disposal rules "
            "for the final choice."
        ),
        topics=[],
    ),
    _card(
        "epa-recycling-faq",
        "Frequent Questions on Recycling",
        "U.S. Environmental Protection Agency (EPA)",
        "Why only accepted items belong in the bin, how contamination hurts recycling and how to check local options.",
        "https://www.epa.gov/recycle/frequent-questions-about-recycling",
        "Frequent questions on recycling",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Local programs may accept different items; "
            "confirm with the local recycling provider."
        ),
        topics=[],
    ),
    _card(
        "epa-li-ion-batteries",
        "Frequent Questions on Lithium-Ion Batteries",
        "U.S. Environmental Protection Agency (EPA)",
        "Why lithium-ion batteries must stay out of trash and recycling bins, and how to tape terminals and recycle them.",
        "https://www.epa.gov/recycle/frequent-questions-lithium-ion-batteries",
        "Frequent questions on lithium-ion batteries",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Use local battery-recycling or household "
            "hazardous waste collection points."
        ),
        topics=[],
    ),
    _card(
        "epa-damaged-batteries",
        "Battery Collection Tip Sheet: End-of-Life Household Small Format Damaged and Defective Batteries",
        "U.S. Environmental Protection Agency (EPA)",
        "How to handle damaged or swollen household batteries: separate, insulate terminals, use non-flammable storage and take to collection.",
        "https://www.epa.gov/electronics-batteries-management/battery-collection-tip-sheet-end-life-household-small-format",
        "Damaged and defective battery collection tip sheet",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Confirm with local household hazardous "
            "waste collection before bringing damaged batteries."
        ),
        topics=[],
    ),
    _card(
        "epa-electronics-recycling",
        "Electronics Donation and Recycling",
        "U.S. Environmental Protection Agency (EPA)",
        "How to donate or recycle electronics: delete personal data, remove batteries and use certified recyclers.",
        "https://www.epa.gov/recycle/electronics-donation-and-recycling",
        "Electronics donation and recycling",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Local programs and certified recyclers set "
            "what they accept; check local options."
        ),
        topics=[],
    ),
    _card(
        "epa-crts",
        "Cathode Ray Tubes (CRTs)",
        "U.S. Environmental Protection Agency (EPA)",
        "Why old CRT televisions and monitors need careful reuse, repair or recycling: lead in the funnel glass.",
        "https://www.epa.gov/hw/cathode-ray-tubes-crts",
        "Cathode ray tubes (CRTs)",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Use local certified electronics recyclers "
            "or collection events for CRTs."
        ),
        topics=[],
    ),
    _card(
        "osha-stored-energy",
        "1910.333 - Selection and use of work practices",
        "Occupational Safety and Health Administration (OSHA)",
        "Stored energy rule: capacitors must be discharged and treated as energized until proven safe.",
        "https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.333",
        "1910.333(b)(2)(ii)(C) stored electric energy",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. workplace rule for qualified workers. Beginners must "
            "treat capacitors as energized and stop; check local rules and "
            "use a qualified local technician."
        ),
        topics=[],
    ),
    _card(
        "osha-lockout-tagout",
        "1910.147 - The control of hazardous energy (lockout/tagout)",
        "Occupational Safety and Health Administration (OSHA)",
        "Stored and residual energy, such as capacitors, must be relieved or restrained before service.",
        "https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.147",
        "1910.147(d)(5) stored energy",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. workplace rule for trained workers. Follow local rules "
            "and use a qualified technician for stored-energy work."
        ),
        topics=[],
    ),
    _card(
        "epa-section608-venting",
        "Stationary Refrigeration - Prohibition on Venting Refrigerants",
        "U.S. Environmental Protection Agency (EPA)",
        "Clean Air Act Section 608 prohibits knowingly venting refrigerants during service, repair or disposal.",
        "https://www.epa.gov/section608/prohibition-venting-refrigerants",
        "Prohibition on venting refrigerants",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal rule. Local rules and your appliance manual also "
            "apply; use a qualified technician."
        ),
        topics=[],
    ),
    _card(
        "epa-appliance-disposal",
        "Appliance Disposal",
        "U.S. Environmental Protection Agency (EPA)",
        "How to dispose of refrigerators, freezers and air conditioners: recover refrigerant and recycle the metal.",
        "https://www.epa.gov/section608/appliance-disposal",
        "Appliance disposal",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Local pick-up, retailer take-back and "
            "scrap rules vary; check local options."
        ),
        topics=[],
    ),
    _card(
        "epa-lead-safe-diy",
        "Lead-Safe Renovations for DIYers",
        "U.S. Environmental Protection Agency (EPA)",
        "Lead-based paint in pre-1978 homes: assume lead, test, contain dust and hire certified help for renovation.",
        "https://www.epa.gov/lead/lead-safe-renovations-diyers",
        "Lead-safe renovations for DIYers",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Local health departments and certified "
            "inspectors can confirm lead hazards in your area."
        ),
        topics=[],
    ),
    _card(
        "epa-asbestos-home",
        "Protect Your Family from Exposures to Asbestos",
        "U.S. Environmental Protection Agency (EPA)",
        "How to recognize, leave alone and safely manage materials that may contain asbestos.",
        "https://www.epa.gov/asbestos/protect-your-family-exposures-asbestos",
        "Protect your family from exposures to asbestos",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Local rules list licensed asbestos "
            "professionals; use one for sampling or removal."
        ),
        topics=[],
    ),
    _card(
        "epa-household-hazardous-waste",
        "Household Hazardous Waste and Demolition",
        "U.S. Environmental Protection Agency (EPA)",
        "Why household hazardous waste never goes down the drain, on the ground or into storm sewers, and how to find collection.",
        "https://www.epa.gov/large-scale-residential-demolition/household-hazardous-waste-and-demolition",
        "Household hazardous waste and demolition",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. State and local household hazardous waste "
            "rules and collection sites vary; check local options."
        ),
        topics=[],
    ),
    _card(
        "perc-propane-cylinders",
        "Safety Guide for Portable Propane Cylinders",
        "Propane Education & Research Council (PERC)",
        "Propane cylinder transport, inspection and disposal: keep upright, never use damaged cylinders, never trash them.",
        "https://propane.com/safety/safety-guide-for-portable-propane-cylinders",
        "Safety guide for portable propane cylinders",
        "PERC material is copyrighted; link to the page and write OffGrid's own summary with credit.",
        "Credit PERC and link to propane.com.",
        local_note=(
            "U.S. propane-industry guidance. Follow local retailer and "
            "household hazardous waste rules for disposal."
        ),
        topics=[],
    ),
    _card(
        "ecfr-173-301",
        "49 CFR 173.301 - General requirements for shipment of compressed gases in cylinders",
        "U.S. Pipeline and Hazardous Materials Safety Administration (PHMSA), eCFR",
        "Damaged, leaking, bulged or corroded cylinders may not be refilled; repair and requalification follow rules.",
        "https://www.ecfr.gov/current/title-49/section-173.301",
        "49 CFR 173.301 general cylinder requirements",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. transport rule. Local suppliers and hazardous waste "
            "programs handle cylinder take-back; ask before moving one."
        ),
        topics=[],
    ),
    _card(
        "epa-mold-cleanup",
        "Mold Cleanup in Your Home",
        "U.S. Environmental Protection Agency (EPA)",
        "Mold cleanup basics: fix moisture, dry within 24 to 48 hours, clean small areas and when to get help.",
        "https://www.epa.gov/mold/mold-cleanup-your-home",
        "Mold cleanup in your home",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Local health or housing services can "
            "advise on large or hidden mold problems."
        ),
        topics=[],
    ),
    _card(
        "cdc-mold-cleanup",
        "Mold Clean Up Guidelines and Recommendations",
        "Centers for Disease Control and Prevention (CDC)",
        "Mold cleanup protection: N95 respirator, gloves, eye protection, fresh air and never mixing cleaners.",
        "https://www.cdc.gov/mold-health/about/clean-up.html",
        "Mold clean up guidelines",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. People with health concerns should "
            "consult a local health professional before cleanup."
        ),
        topics=[],
    ),
    _card(
        "cdc-bleach-safety",
        "How to Safely Clean and Sanitize with Bleach",
        "Centers for Disease Control and Prevention (CDC)",
        "Never mix bleach with ammonia or other cleaners; wear gloves and eye protection and ventilate.",
        "https://www.cdc.gov/natural-disasters/safety/how-to-safely-clean-and-sanitize-with-bleach.html",
        "How to safely clean and sanitize with bleach",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Follow product labels and local "
            "health advice for cleaning products."
        ),
        topics=[],
    ),
    _card(
        "cpsc-extension-cords",
        "Household Extension Cords Can Cause Fires",
        "Consumer Product Safety Commission (CPSC)",
        "Damaged cords, hot plugs and overloaded extension cords: signs to spot and why to replace, not tape, damaged cords.",
        "https://www.cpsc.gov/s3fs-public/5032.pdf",
        "Household extension cords can cause fires",
        _PUBLIC_DOMAIN_US,
        _ATTRIBUTION_US,
        local_note=(
            "U.S. federal guidance. Local electrical codes and a qualified "
            "electrician govern fixed wiring."
        ),
        topics=[],
    ),
    # Non-U.S. authoritative sources, added beside the U.S. cards so topics
    # that only had U.S. links also cite a source from another country.
    _card(
        "uk-fire-safety-home",
        "Fire safety in the home (accessible version)",
        "UK Home Office (GOV.UK)",
        "Home fire safety: smoke alarms, common fire causes such as cooking, a safe escape plan and a bedtime check.",
        "https://www.gov.uk/government/publications/make-your-home-safe-from-fire/fire-safety-in-the-home-accessible-version",
        "Contents: smoke alarms, preventing fires, escape plan, bedtime check",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Home Office and link to GOV.UK.",
        local_note=(
            "UK guidance for England. Check your local rules, home equipment "
            "manual and emergency services before high-risk work."
        ),
        topics=[
            "fire-safety",
            "survival-fire-basics",
            "survival-vehicle-rv-safety",
            "fire-cooking-safety",
            "fire-smoke-alarms-extinguishers",
        ],
    ),
    _card(
        "hse-work-equipment",
        "Using work equipment safely",
        "UK Health and Safety Executive (HSE)",
        "Brief guide to safe work equipment: suitable equipment, maintenance, inspection, guarding and operator training.",
        "https://www.hse.gov.uk/pubns/indg229.htm",
        "Brief guide INDG229 (whole leaflet)",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Health and Safety Executive and link to HSE.gov.uk.",
        local_note=(
            "UK guidance written for workplaces. Check your local rules, tool "
            "manual and emergency services before high-risk work."
        ),
        topics=[
            "mechanical-tool-safety",
            "mechanical-fasteners",
            "toolcraft-care",
            "toolcraft-choosing-tools",
            "survival-tools-knife-safety",
            "toolcraft-sharpening-edges",
            "toolcraft-workshop-storage",
            "repair-parts-manuals",
            "repair-maintenance-log",
            "mechanical-troubleshooting",
            "scavenging-safe-salvage",
            "scavenging-tool-and-fastener-rescue",
        ],
    ),
    _card(
        "think-cycle-safety",
        "Cycle safety",
        "UK Department for Transport (THINK!)",
        "Cycle safety advice for cyclists and drivers: staying alert, road position, signalling, lights and road conditions.",
        "https://www.think.gov.uk/cycle-safety",
        "Advice for cyclists and drivers",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Department for Transport (THINK!) and link to think.gov.uk.",
        local_note=(
            "UK road safety guidance. Check your local traffic rules, cycle "
            "manual and emergency services before riding."
        ),
        topics=["mechanical-bicycle"],
    ),
    _card(
        "ncsc-top-tips",
        "Top tips for staying secure online",
        "UK National Cyber Security Centre (NCSC)",
        "Simple steps to protect accounts, devices and data: strong separate passwords, two-factor authentication, updates and backups.",
        "https://www.ncsc.gov.uk/collection/top-tips-for-staying-secure-online",
        "Protect your accounts, devices and data",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK National Cyber Security Centre and link to ncsc.gov.uk.",
        local_note=(
            "UK government guidance for the public. Check your local rules, "
            "device settings and recovery options before changes."
        ),
        topics=["security-digital-privacy", "security-accounts-backups"],
    ),
    _card(
        "fsa-food-safety-home",
        "Food safety and hygiene at home",
        "UK Food Standards Agency (FSA)",
        "Home food safety: cleaning, cooking, chilling and avoiding cross-contamination to prevent food poisoning.",
        "https://www.food.gov.uk/food-safety-and-hygiene/food-safety-and-hygiene-at-home",
        "Food safety at home: cleaning, cooking, cross-contamination and chilling",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Food Standards Agency and link to food.gov.uk.",
        local_note=(
            "UK food safety guidance. Check your local food safety advice, "
            "product labels and health services before preserving food."
        ),
        topics=["food-preservation", "food-pantry-planning", "food-safe-handling"],
    ),
    _card(
        "rhs-composting",
        "Composting",
        "Royal Horticultural Society (RHS, UK)",
        "Home composting: mixing green and brown waste, bin placement, turning, when compost is ready and problem solving.",
        "https://www.rhs.org.uk/soil-composts-mulches/composting",
        "RHS Advice Guide: why make compost, how to compost, problem solving",
        "© Royal Horticultural Society. Personal study and attribution only; do not copy or republish text.",
        "Credit the Royal Horticultural Society (RHS) and link to rhs.org.uk.",
        local_note=(
            "UK gardening guidance. Check your local rules and gardening "
            "advice for pests, water use and compostable materials."
        ),
        topics=["agriculture-composting"],
    ),
    _card(
        "rhs-crop-rotation",
        "Crop rotation",
        "Royal Horticultural Society (RHS, UK)",
        "Crop rotation: grow vegetable families on a different part of the plot each year to reduce pests and diseases and balance soil nutrients.",
        "https://www.rhs.org.uk/vegetables/crop-rotation",
        "RHS Advice Guide: benefits of crop rotation and how to plan it",
        "© Royal Horticultural Society. Personal study and attribution only; do not copy or republish text.",
        "Credit the Royal Horticultural Society (RHS) and link to rhs.org.uk.",
        local_note=(
            "UK gardening guidance. Check your local rules and gardening "
            "advice for crop families, seed sources and soil conditions."
        ),
        topics=["agriculture-crop-rotation"],
    ),
    _card(
        "metoffice-weather-warnings",
        "Weather warnings guide",
        "UK Met Office",
        "How the UK National Severe Weather Warning Service works, what warning colours mean and what to do before and during severe weather.",
        "https://weather.metoffice.gov.uk/guides/warnings",
        "Weather warnings guide: warning service, colours and impact tables",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Met Office and link to metoffice.gov.uk.",
        local_note=(
            "UK weather warning service. Check your local official forecast, "
            "warnings and emergency services for your country."
        ),
        topics=[
            "weather-reading",
            "weather-clouds-fronts",
            "weather-severe-safety",
            "weather-observation-log",
            "survival-weather-awareness",
            "survival-exposure-protection",
            "survival-clothing-layering",
            "radio-weather-alerts",
        ],
    ),
    _card(
        "uk-prepare-emergencies",
        "Get prepared for emergencies",
        "UK Cabinet Office (GOV.UK Prepare)",
        "Simple steps to prepare a household for emergencies and disruption: check what you already have, build supplies and make a plan.",
        "https://prepare.campaign.gov.uk/get-prepared-for-emergencies",
        "Get prepared for emergencies: Be Ready checklist and basic steps",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Cabinet Office (GOV.UK Prepare) and link to the page.",
        local_note=(
            "UK emergency preparation guidance. Check your local emergency "
            "numbers, rules and official alerts for your country."
        ),
        topics=[
            "planning-emergency",
            "planning-emergency-kit",
            "planning-communication-drills",
            "planning-continuity-review",
            "survival-priorities",
            "survival-kits-and-checklists",
            "survival-shelter-emergency",
            "shelter-indoor-emergency",
        ],
    ),
    _card(
        "uk-caring-for-pets",
        "Caring for pets",
        "UK Government (GOV.UK)",
        "Basic duties of pet care: proper diet and fresh water, suitable living space, keeping animals with or away from others as needed, and protection from pain and disease.",
        "https://www.gov.uk/caring-for-pets",
        "How to care for your pet",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Government and link to GOV.UK.",
        local_note=(
            "UK animal welfare guidance. Check your local animal welfare rules "
            "and a local veterinarian for health problems."
        ),
        topics=[
            "animal-care-basics",
            "animal-care-water-feed",
            "animal-care-health-observation",
            "animal-care-disaster-plan",
        ],
    ),
    _card(
        "ofcom-amateur-radio",
        "Amateur radio",
        "Ofcom (UK)",
        "Amateur radio in the UK: what it is, licence levels, applying for or amending a licence and guidance for licensees.",
        "https://www.ofcom.org.uk/amateur-radio",
        "Amateur radio landing page and licensee guidance links",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit Ofcom and link to ofcom.org.uk.",
        local_note=(
            "UK radio licensing guidance. Check your local licensing rules and "
            "allowed frequencies before transmitting."
        ),
        topics=["radio-basics", "radio-licensing-channels", "radio-net-practice"],
    ),
    _card(
        "esf-extension-leads",
        "Extension leads, cable reels and block adaptors",
        "Electrical Safety First (UK charity)",
        "Extension lead and cable reel safety: current ratings, thermal cut-outs, safe loading and when not to use a damaged lead.",
        "https://www.electricalsafetyfirst.org.uk/safety-advice/home-and-people/house-maintenance/extension-leads-cable-reels-and-block-adaptors",
        "Extension leads, cable reels and block adaptors: usage and safety",
        "© Electrical Safety First (UK charity). Personal study and attribution only; do not copy or republish text.",
        "Credit Electrical Safety First and link to electricalsafetyfirst.org.uk.",
        local_note=(
            "UK electrical safety guidance. Check your local electrical rules, "
            "plug type and a qualified electrician for fixed wiring."
        ),
        topics=[
            "electrical-safety",
            "electrical-multimeter",
            "repair-cords-and-casings",
        ],
    ),
    # Non-U.S. partner cards added for topics that previously had only U.S. links.
    _card(
        "recyclenow-recycling",
        "Recycle Now",
        "WRAP (UK charity)",
        "UK recycling campaign: what can be recycled at home, local rules, "
        "contamination and how to find your local recycling service.",
        "https://www.recyclenow.com/how-to-recycle",
        "Recycle Now home and how-to-recycle guides",
        "WRAP/Recycle Now text is copyrighted; link to the page and write "
        "OffGrid's own summary with credit.",
        "Credit WRAP and Recycle Now and link to recyclenow.com.",
        local_note=(
            "UK recycling guidance. Local collection rules differ, so check "
            "your own recycling provider first."
        ),
        topics=[
            "recycling-reduce-reuse-recycle",
            "scavenging-material-sorting",
            "recycling-disposal-right-answer",
            "scavenging-identify-materials",
            "scavenging-reuse-pathways",
            "scavenging-upcycle-plan",
            "scavenging-upcycling-project",
            "scavenging-recycling-capstone",
        ],
    ),
    _card(
        "rhs-gardening-advice",
        "Gardening advice",
        "Royal Horticultural Society (RHS, UK)",
        "UK gardening advice hub: growing, soil, composting, pests, weather "
        "and seasonal tasks.",
        "https://www.rhs.org.uk/advice",
        "RHS advice hub",
        "© Royal Horticultural Society. Personal study and attribution only; "
        "do not copy or republish text.",
        "Credit the Royal Horticultural Society (RHS) and link to rhs.org.uk.",
        local_note=(
            "UK gardening guidance. Check your local climate, rules and "
            "extension advice before acting."
        ),
        topics=[
            "agriculture-soil-basics",
            "agriculture-composting",
            "food-preservation",
            "animal-care-basics",
            "repair-decision",
            "textiles-mending",
            "survival-tools-knife-safety",
        ],
    ),
    _card(
        "mrew-stay-safe",
        "Stay safe in the mountains",
        "Mountain Rescue England and Wales (MREW)",
        "Outdoor safety: planning, kit, weather, navigation, signaling and "
        "what to do if you get lost.",
        "https://www.mountain.rescue.org.uk/safety",
        "Stay safe page and Fact File 6",
        "Mountain Rescue England and Wales material is copyrighted; link to "
        "the page and write OffGrid's own summary with credit.",
        "Credit Mountain Rescue England and Wales and link to mountain.rescue.org.uk.",
        local_note=(
            "UK mountain safety guidance. Check your local terrain, weather "
            "forecast and emergency services before going out."
        ),
        topics=[
            "survival-signaling",
            "survival-navigation-route",
            "survival-first-five-minutes",
            "survival-group-drill",
            "survival-study-capstone",
        ],
    ),
    _card(
        "fsa-safe-foraging",
        "Guidance for safe foraging",
        "UK Food Standards Agency (FSA)",
        "Safe foraging: identify plants with certainty, avoid polluted sites, "
        "wash harvests and cook foraged food thoroughly.",
        "https://www.food.gov.uk/safety-hygiene/guidance-for-safe-foraging",
        "Guidance for safe foraging (whole page)",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Food Standards Agency and link to food.gov.uk.",
        local_note=(
            "UK foraging guidance. Check local rules and never eat wild food "
            "without certain identification."
        ),
        topics=["survival-food-foraging-limits"],
    ),
    _card(
        "nhs-hand-hygiene",
        "How to wash your hands",
        "National Health Service (UK)",
        "Handwashing steps, when to wash and how long to wash for.",
        "https://www.nhs.uk/live-well/best-way-to-wash-your-hands/",
        "How to wash your hands",
        "NHS website content is generally available under the Open Government "
        "Licence v3.0 with conditions; credit NHS and link to the page.",
        "Credit NHS and link to nhs.uk. Do not use NHS logos.",
        local_note=(
            "UK hygiene guidance. Check your local public-health advice."
        ),
        topics=["survival-hygiene-sanitation"],
    ),
    _card(
        "metoffice-cold-weather-driving",
        "Cold weather and driving",
        "UK Met Office",
        "Winter driving checks, emergency kit and what to do if you break down.",
        "https://weather.metoffice.gov.uk/warnings-and-advice/seasonal-advice/travel/cold-weather-and-driving",
        "Cold weather and driving",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Met Office and link to metoffice.gov.uk.",
        local_note=(
            "UK weather and driving guidance. Check your local forecast, "
            "road rules and emergency services."
        ),
        topics=["survival-vehicle-breakdown"],
    ),
    _card(
        "nsw-rfs-prepare-home",
        "Prepare your home for bush fire",
        "NSW Rural Fire Service (Australia)",
        "Prepare a home for bush fire: clear gutters and dry fuel, keep access and water supplies ready, and make a survival plan.",
        "https://www.rfs.nsw.gov.au/plan-and-prepare/prepare-your-property",
        "Prepare your home",
        "© State of New South Wales (NSW Rural Fire Service). Personal study and attribution only; do not copy or republish text.",
        "Credit the NSW Rural Fire Service and link to rfs.nsw.gov.au.",
        local_note=(
            "Australian bush fire guidance. Check your local fire authority, "
            "fire danger ratings and emergency services."
        ),
        topics=["fire-wildfire-preparedness"],
    ),
    _card(
        "nhs-keep-warm",
        "Winter vaccinations and winter health",
        "National Health Service (UK)",
        "Winter warmth advice: heating homes to a comfortable temperature, staying warm safely and checking on others.",
        "https://www.nhs.uk/live-well/seasonal-health/keep-warm-keep-well",
        "Keep warm and get help with heating",
        "NHS website content is generally available under the Open Government "
        "Licence v3.0 with conditions; credit NHS and link to the page.",
        "Credit NHS and link to nhs.uk. Do not use NHS logos.",
        local_note=(
            "UK cold-weather health guidance. Check your local weather "
            "warnings and health advice."
        ),
        topics=["survival-shelter"],
    ),
    _card(
        "nhs-carbon-monoxide",
        "Carbon monoxide poisoning",
        "National Health Service (UK)",
        "Carbon monoxide poisoning: sources, symptoms and when to get urgent help.",
        "https://www.nhs.uk/conditions/carbon-monoxide-poisoning",
        "Overview, symptoms and urgent advice",
        "NHS website content is generally available under the Open Government "
        "Licence v3.0 with conditions; credit NHS and link to the page.",
        "Credit NHS and link to nhs.uk. Do not use NHS logos.",
        local_note=(
            "UK health guidance. Check your local gas safety rules and "
            "emergency services."
        ),
        topics=["shelter-heating-carbon-monoxide"],
    ),
    _card(
        "est-draught-proofing",
        "Draught proofing",
        "Energy Saving Trust (UK charity)",
        "Draught proofing: sealing gaps around doors, windows and floors to keep heat in without blocking ventilation.",
        "https://energysavingtrust.org.uk/advice/draught-proofing/",
        "Draught proofing advice",
        "© Energy Saving Trust. Personal study and attribution only; do not copy or republish text.",
        "Credit Energy Saving Trust and link to energysavingtrust.org.uk.",
        local_note=(
            "UK energy advice. Check your local building rules and keep "
            "ventilation clear."
        ),
        topics=["shelter-weatherproofing"],
    ),
    _card(
        "lfhw-good-food-habits",
        "Good food habits",
        "Love Food Hate Waste (WRAP, UK)",
        "Food storage and planning habits: store food correctly, check fridge temperature and use food before it goes to waste.",
        "https://www.lovefoodhatewaste.com/good-food-habits",
        "Good food habits",
        "WRAP/Love Food Hate Waste text is copyrighted; link to the page and write OffGrid's own summary with credit.",
        "Credit WRAP and Love Food Hate Waste and link to lovefoodhatewaste.com.",
        local_note=(
            "UK food storage guidance. Check your local food safety advice "
            "and product labels."
        ),
        topics=["food-storage-waste-audit"],
    ),
    _card(
        "uk-be-ready-water",
        "Water supply interruptions or outages",
        "UK Cabinet Office (GOV.UK Be Ready)",
        "Household water outage planning: stored water amounts, safe alternative sources, treatment and who to contact.",
        "https://beready.campaign.gov.uk/be-informed-about-hazards/water-supply-interruptions-or-outages",
        "Actions to take to prepare for water outages",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Cabinet Office (GOV.UK Be Ready) and link to the page.",
        local_note=(
            "UK water outage guidance. Check your local water supplier, "
            "health advice and emergency services."
        ),
        topics=["water-source-emergency-plan"],
    ),
    # Non-U.S. partner cards added for the remaining 41 topics across
    # scavenging, energy, navigation, security, textiles, repair, agriculture,
    # electrical, toolcraft, radio and mechanical. Each link was checked live
    # before it was added; the cards stay beside the U.S. sources so readers
    # outside the United States can compare guidance from their own country.
    _card(
        "os-compass-guide",
        "How to Use a Compass: A Step-by-Step Guide",
        "Ordnance Survey (OS GetOutside, UK)",
        "Compass basics: lining up points on the map, setting grid north, adjusting for magnetic variation and following a bearing on the ground.",
        "https://getoutside.ordnancesurvey.co.uk/guides/a-beginners-guide-to-using-a-compass",
        "How to use a compass: quick steps and step-by-step guide",
        "© Ordnance Survey Limited. Personal study and attribution only; do not copy or republish text or map extracts.",
        "Credit Ordnance Survey and link to ordnancesurvey.co.uk.",
        local_note=(
            "UK map and compass guidance. Check your local map, magnetic "
            "variation and land rules before walking."
        ),
        topics=[
            "navigation-map-compass",
            "navigation-terrain-offline-maps",
        ],
    ),
    _card(
        "os-map-reading",
        "Map reading made easy",
        "Ordnance Survey (UK)",
        "Beginner map reading: compass points, map symbols, scale, measuring distance and matching the map to the ground.",
        "https://www.ordnancesurvey.co.uk/documents/resources/map-reading-made-easy.pdf",
        "Map reading made easy (whole booklet)",
        "© Ordnance Survey Limited. Personal study and attribution only; do not copy or republish text or map extracts.",
        "Credit Ordnance Survey and link to ordnancesurvey.co.uk.",
        local_note=(
            "UK map reading guidance. Check your local map symbols, scale "
            "and access rules before planning a walk."
        ),
        topics=[
            "navigation-map-compass",
            "navigation-terrain-offline-maps",
            "navigation-pace-distance",
        ],
    ),
    _card(
        "os-measuring-distance",
        "An Advanced Guide to Measuring Distance",
        "Ordnance Survey (OS GetOutside, UK)",
        "Turning map distance into ground distance with pacing and timing, and adjusting for slopes and rough ground.",
        "https://getoutside.ordnancesurvey.co.uk/guides/advanced-guide-measuring-distance/",
        "Pacing and timing sections",
        "© Ordnance Survey Limited. Personal study and attribution only; do not copy or republish text or map extracts.",
        "Credit Ordnance Survey and link to ordnancesurvey.co.uk.",
        local_note=(
            "UK navigation guidance. Check your local map, terrain and "
            "weather before walking."
        ),
        topics=[
            "navigation-map-compass",
            "navigation-pace-distance",
            "navigation-route-drill",
        ],
    ),
    _card(
        "os-route-planning",
        "Planning a walking route in 5 easy steps",
        "Ordnance Survey (OS GetOutside, UK)",
        "Route planning steps: choosing paths and quiet roads, plotting the route on a map, estimating distance and checking the plan.",
        "https://getoutside.ordnancesurvey.co.uk/guides/planning-a-walking-route-in-5-easy-steps",
        "Planning a walking route in 5 easy steps",
        "© Ordnance Survey Limited. Personal study and attribution only; do not copy or republish text or map extracts.",
        "Credit Ordnance Survey and link to ordnancesurvey.co.uk.",
        local_note=(
            "UK walking guidance. Check your local access rules, weather "
            "and emergency services before walking."
        ),
        topics=["navigation-route-drill"],
    ),
    _card(
        "bmc-navigation-techniques",
        "Navigation: a few navigation techniques",
        "British Mountaineering Council (BMC, UK)",
        "Walking on a compass bearing, estimating distance by pacing and timing, contouring and planning bearings for tricky ground.",
        "https://www.thebmc.co.uk/en/navigation-a-few-navigation-techniques",
        "Walking on a bearing, estimating distance and advance bearings",
        "British Mountaineering Council text and images are copyrighted; link to the page and write OffGrid's own summary with credit.",
        "Credit the British Mountaineering Council and link to thebmc.co.uk.",
        local_note=(
            "UK hill and mountain guidance. Check your local terrain, weather "
            "forecast and emergency services before going out."
        ),
        topics=[
            "navigation-map-compass",
            "navigation-pace-distance",
            "navigation-terrain-offline-maps",
            "navigation-route-drill",
        ],
    ),
    _card(
        "est-solar-panels",
        "Solar panels",
        "Energy Saving Trust (UK charity)",
        "How rooftop solar panels work, what affects output such as shading and roof direction, and how battery storage changes the plan.",
        "https://energysavingtrust.org.uk/advice/solar-panels",
        "Solar panels: how they work, best use and battery storage",
        "© Energy Saving Trust. Personal study and attribution only; do not copy or republish text.",
        "Credit Energy Saving Trust and link to energysavingtrust.org.uk.",
        local_note=(
            "UK energy advice. Check your local rules, installer "
            "qualifications and electrical codes before any solar work."
        ),
        topics=[
            "energy-solar-basics",
            "energy-charge-controller-fusing",
            "energy-power-audit",
        ],
    ),
    _card(
        "est-battery-storage",
        "Battery storage",
        "Energy Saving Trust (UK charity)",
        "How home battery storage works with solar panels or cheap tariffs, and what to weigh before choosing a battery.",
        "https://energysavingtrust.org.uk/advice/battery-storage",
        "Battery storage: how it works and what to consider",
        "© Energy Saving Trust. Personal study and attribution only; do not copy or republish text.",
        "Credit Energy Saving Trust and link to energysavingtrust.org.uk.",
        local_note=(
            "UK energy advice. Check your local rules, product manual and "
            "a qualified installer before battery work."
        ),
        topics=[
            "energy-battery-basics",
            "energy-solar-basics",
            "energy-charge-controller-fusing",
        ],
    ),
    _card(
        "yourhome-batteries",
        "Batteries",
        "Australian Government (YourHome)",
        "Battery types, installation and maintenance checks, and safe disposal and recycling for home energy storage.",
        "https://www.yourhome.gov.au/energy/batteries",
        "Key points, types of batteries, installation and maintenance, safe disposal and recycling",
        "Australian Government material; link to the page and summarize in OffGrid's own words with credit. Check the page for copyright terms.",
        "Credit the Australian Government YourHome guide and link to yourhome.gov.au.",
        local_note=(
            "Australian energy guidance. Check your local electrical rules, "
            "product manual and a qualified installer before battery work."
        ),
        topics=[
            "energy-battery-basics",
            "energy-solar-basics",
            "energy-charge-controller-fusing",
        ],
    ),
    _card(
        "sa-home-energy-audit",
        "Audit your home energy use",
        "Government of South Australia (SA.GOV.AU)",
        "A manual home energy audit walk-through: heating, cooling, hot water, lighting and appliances, with a short checklist for each area.",
        "https://www.sa.gov.au/topics/energy-and-environment/using-saving-energy/home-energy-audits/do-a-home-energy-audit",
        "Audit your home energy use: manual audits",
        "© Government of South Australia. Personal study and attribution only; check the page for copyright terms.",
        "Credit the Government of South Australia and link to sa.gov.au.",
        local_note=(
            "South Australian energy guidance. Check your local energy "
            "advice and tariffs for your own home."
        ),
        topics=["energy-power-audit"],
    ),
    _card(
        "hse-batteries-safe",
        "Using electric storage batteries safely (INDG139)",
        "UK Health and Safety Executive (HSE)",
        "Safe battery work: eye protection, keeping metal objects and ignition sources away, correct charging areas and correct connection order.",
        "https://www.hse.gov.uk/PUBNS/indg139.pdf",
        "Work safely checklist and charging guidance (INDG139)",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Health and Safety Executive and link to HSE.gov.uk.",
        local_note=(
            "UK workplace battery guidance. Check your local rules, battery "
            "manual and a qualified technician for large battery systems."
        ),
        topics=[
            "energy-battery-basics",
            "electrical-low-voltage-circuits",
            "electrical-troubleshooting-low-voltage",
        ],
    ),
    _card(
        "hse-gs38-test-equipment",
        "Electrical test equipment for use on low voltage electrical systems (GS38)",
        "UK Health and Safety Executive (HSE)",
        "Choosing and using test equipment on low-voltage systems: insulated probes and leads, fused leads, correct meter function and checking the instrument before use.",
        "https://www.hse.gov.uk/pubns/books/gs38.htm",
        "GS38 (Fourth edition): selecting and using test equipment",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Health and Safety Executive and link to HSE.gov.uk.",
        local_note=(
            "UK electrical testing guidance for low-voltage systems. "
            "Beginners stay on unplugged battery circuits; check local "
            "rules and use a qualified electrician for fixed wiring."
        ),
        topics=[
            "electrical-low-voltage-circuits",
            "electrical-troubleshooting-low-voltage",
            "scavenging-test-before-reuse",
        ],
    ),
    _card(
        "esf-usb-chargers",
        "USB chargers: usage and safety",
        "Electrical Safety First (UK charity)",
        "Buying and using USB chargers safely: reputable sellers, correct voltage and current ratings, keeping chargers cool and dry, and unplugging after charging.",
        "https://www.electricalsafetyfirst.org.uk/safety-advice/products-and-appliances/gadgets-entertainment/usb-chargers/",
        "Buying a USB charger and using a USB charger safely",
        "© Electrical Safety First (UK charity). Personal study and attribution only; do not copy or republish text.",
        "Credit Electrical Safety First and link to electricalsafetyfirst.org.uk.",
        local_note=(
            "UK electrical safety guidance. Check your local plug type, "
            "charger manual and a qualified electrician for fixed wiring."
        ),
        topics=[
            "electrical-low-voltage-circuits",
            "electrical-troubleshooting-low-voltage",
        ],
    ),
    _card(
        "ncsc-penetration-testing",
        "Penetration testing",
        "UK National Cyber Security Centre (NCSC)",
        "What penetration testing covers, how to scope an authorised test and what a model test engagement includes.",
        "https://www.ncsc.gov.uk/guidance/penetration-testing",
        "Guidance: penetration testing",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK National Cyber Security Centre and link to ncsc.gov.uk.",
        local_note=(
            "UK cyber security guidance. Get written permission first and "
            "check your local computer-misuse law before testing."
        ),
        topics=["security-authorized-testing"],
    ),
    _card(
        "ncsc-backups",
        "Backing up your data",
        "UK National Cyber Security Centre (NCSC)",
        "Why backups matter, online and offline backup options, and keeping the backup separate from the device it protects.",
        "https://www.ncsc.gov.uk/collection/small-organisations-guide-to-cyber-security/backing-up-your-data",
        "Small organisations guide: backing up your data",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK National Cyber Security Centre and link to ncsc.gov.uk.",
        local_note=(
            "UK cyber security guidance. Check your local rules and test "
            "your own restore before you rely on a backup."
        ),
        topics=[
            "security-accounts-backups",
            "security-incident-response",
        ],
    ),
    _card(
        "ncsc-incident-management",
        "Incident management",
        "UK National Cyber Security Centre (NCSC)",
        "How to plan for, detect, respond to and recover from a cyber incident, including an incident response plan and key contacts.",
        "https://www.ncsc.gov.uk/collection/incident-management",
        "Incident management guidance collection",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK National Cyber Security Centre and link to ncsc.gov.uk.",
        local_note=(
            "UK cyber security guidance. Check your local reporting routes "
            "and bank or service contacts for a real incident."
        ),
        topics=[
            "security-incident-response",
            "security-accounts-backups",
        ],
    ),
    _card(
        "uk-emergency-alerts",
        "About Emergency Alerts",
        "UK Cabinet Office (GOV.UK)",
        "How the UK Emergency Alerts system sends warning and advice to phones in a life-threatening emergency, and how to check an alert is genuine.",
        "https://www.gov.uk/alerts",
        "About Emergency Alerts: reasons for alerts and checking a message",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Cabinet Office and link to GOV.UK.",
        local_note=(
            "UK emergency alert service. Check your local official alert "
            "system and emergency services for your country."
        ),
        topics=["radio-weather-alerts"],
    ),
    _card(
        "rhs-sowing-vegetable-seeds",
        "Sowing vegetable seeds",
        "Royal Horticultural Society (RHS, UK)",
        "Planning, timing, sowing methods, thinning and aftercare for vegetable seeds sown outdoors.",
        "https://www.rhs.org.uk/vegetables/seeds-sowing",
        "Sowing vegetable seeds: how to sow and aftercare",
        "© Royal Horticultural Society. Personal study and attribution only; do not copy or republish text.",
        "Credit the Royal Horticultural Society (RHS) and link to rhs.org.uk.",
        local_note=(
            "UK gardening guidance. Check your local climate, seed packet "
            "and garden rules before sowing."
        ),
        topics=[
            "agriculture-seed-starting",
            "agriculture-seed-saving-records",
        ],
    ),
    _card(
        "rhs-seed-collecting-storing",
        "Seed: collecting and storing",
        "Royal Horticultural Society (RHS, UK)",
        "When and how to collect ripe seed, dry and label it, and store it in paper packets in an airtight container in cool, dry conditions.",
        "https://www.rhs.org.uk/propagation/seed-collecting-storing",
        "Seed: collecting and storing (quick facts and steps)",
        "© Royal Horticultural Society. Personal study and attribution only; do not copy or republish text.",
        "Credit the Royal Horticultural Society (RHS) and link to rhs.org.uk.",
        local_note=(
            "UK gardening guidance. Check your local climate, seed rules "
            "and garden conditions before saving seed."
        ),
        topics=[
            "agriculture-seed-saving-records",
            "agriculture-seed-starting",
        ],
    ),
    _card(
        "rhs-sharpening-tools",
        "Sharpening hand tools",
        "Royal Horticultural Society (RHS, UK)",
        "Types of sharpening tools such as whetstones, diamond tools, steels and files, and how to sharpen cutting and cultivation tools safely.",
        "https://www.rhs.org.uk/garden-jobs/sharpening-tools",
        "Sharpening hand tools: types of sharpening tools and method",
        "© Royal Horticultural Society. Personal study and attribution only; do not copy or republish text.",
        "Credit the Royal Horticultural Society (RHS) and link to rhs.org.uk.",
        local_note=(
            "UK gardening guidance. Check your local rules, tool manual "
            "and maker's instructions before sharpening."
        ),
        topics=[
            "toolcraft-sharpening-edges",
            "toolcraft-workshop-storage",
        ],
    ),
    _card(
        "rhs-cleaning-tools",
        "Cleaning hand tools",
        "Royal Horticultural Society (RHS, UK)",
        "Cleaning, drying, oiling and storing hand tools to slow rust and keep wooden handles sound, and cleaning cutting blades.",
        "https://www.rhs.org.uk/garden-jobs/cleaning-tools",
        "Cleaning hand tools: cultivation tools, cutting tools and storage",
        "© Royal Horticultural Society. Personal study and attribution only; do not copy or republish text.",
        "Credit the Royal Horticultural Society (RHS) and link to rhs.org.uk.",
        local_note=(
            "UK gardening guidance. Check your local rules, tool manual "
            "and maker's instructions before cleaning or storing tools."
        ),
        topics=[
            "toolcraft-workshop-storage",
            "toolcraft-sharpening-edges",
        ],
    ),
    _card(
        "hse-maintenance-work-equipment",
        "Maintenance of work equipment",
        "UK Health and Safety Executive (HSE)",
        "Why equipment maintenance matters: planned checks, using the manufacturer's instructions, safe isolation and reporting damaged or faulty equipment.",
        "https://www.hse.gov.uk/work-equipment-machinery/maintenance.htm",
        "Maintenance of work equipment: why it matters and actions to reduce risk",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Health and Safety Executive and link to HSE.gov.uk.",
        local_note=(
            "UK workplace guidance. Check your local rules, equipment "
            "manual and a qualified technician for real repairs."
        ),
        topics=[
            "repair-troubleshooting",
            "repair-parts-manuals",
            "repair-maintenance-log",
            "mechanical-troubleshooting",
        ],
    ),
    _card(
        "hse-inspection-work-equipment",
        "Inspection of work equipment",
        "UK Health and Safety Executive (HSE)",
        "What an inspection checks, when a quick pre-use visual check is enough, when formal inspection is needed and how to record it.",
        "https://www.hse.gov.uk/work-equipment-machinery/inspection.htm",
        "Inspection of work equipment: purpose, frequency and records",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Health and Safety Executive and link to HSE.gov.uk.",
        local_note=(
            "UK workplace guidance. Check your local rules, equipment "
            "manual and a qualified technician for real repairs."
        ),
        topics=[
            "repair-maintenance-log",
            "mechanical-troubleshooting",
            "scavenging-safe-salvage",
            "scavenging-tool-and-fastener-rescue",
        ],
    ),
    _card(
        "restart-fixing-tips",
        "Top tips: fixing cameras, laptops, printers and smartphones",
        "The Restart Project (UK charity)",
        "First checks for common device faults, such as a weak battery, a full memory card, overheating or a slow startup, before seeking repair help.",
        "https://therestartproject.org/top-tips-fixing-cameras-laptops-printers-mobiles",
        "Top tips by device type, with links to the Restarters repair wiki",
        "© The Restart Project. Personal study and attribution only; link to the page and write OffGrid's own summary with credit.",
        "Credit The Restart Project and link to therestartproject.org.",
        local_note=(
            "UK community repair guidance. Check your local repair event "
            "or repair shop and the device manual before opening anything."
        ),
        topics=["repair-troubleshooting"],
    ),
    _card(
        "oxfam-visible-mending",
        "Guide to Visible Mending Ideas & Techniques",
        "Oxfam GB (UK charity)",
        "Visible mending for worn or damaged clothes: patching, small even stitches and ways to make repairs last.",
        "https://www.oxfam.org.uk/oxfam-in-action/oxfam-blog/guide-to-visible-mending-techniques-ideas",
        "Guide to visible mending techniques and ideas",
        "© Oxfam GB. Personal study and attribution only; link to the page and write OffGrid's own summary with credit.",
        "Credit Oxfam GB and link to oxfam.org.uk.",
        local_note=(
            "UK clothes-repair guidance. Check your local textile recycling "
            "rules and the garment care label."
        ),
        topics=[
            "textiles-basic-stitches",
            "textiles-gear-repair",
            "textiles-care-and-reproofing",
        ],
    ),
    _card(
        "bmc-waterproof-care",
        "Tech skills: caring for waterproofs",
        "British Mountaineering Council (BMC, UK)",
        "Washing waterproof clothing with a suitable product, checking the care label, reactivating the water-repellent finish with heat and when to reproof.",
        "https://services.thebmc.co.uk/tech-skills-caring-for-waterproofs",
        "Tech skills: caring for waterproofs",
        "British Mountaineering Council text and images are copyrighted; link to the page and write OffGrid's own summary with credit.",
        "Credit the British Mountaineering Council and link to thebmc.co.uk.",
        local_note=(
            "UK outdoor gear guidance. Always follow the garment care label "
            "and check local product rules."
        ),
        topics=[
            "textiles-care-and-reproofing",
            "textiles-gear-repair",
        ],
    ),
    _card(
        "recyclenow-clothing-textiles",
        "Clothing and textiles",
        "WRAP / Recycle Now (UK)",
        "Keeping clothes and textiles in use, recycling them at local points and where to find local clothing and textile recycling.",
        "https://www.recyclenow.com/recycle-an-item/clothing-textiles",
        "Clothing and textiles: recycle at home, recycle out of home and local locator",
        "WRAP/Recycle Now text is copyrighted; link to the page and write OffGrid's own summary with credit.",
        "Credit WRAP and Recycle Now and link to recyclenow.com.",
        local_note=(
            "UK clothing and textile recycling guidance. Check your own "
            "local collection rules first."
        ),
        topics=[
            "textiles-care-and-reproofing",
            "textiles-basic-stitches",
            "textiles-gear-repair",
        ],
    ),
    _card(
        "govuk-asbestos",
        "Asbestos",
        "UK Health Security Agency (GOV.UK)",
        "Where asbestos is found, its health effects and what to do if you find it in a building: do not repair or remove it yourself and get advice from the local council.",
        "https://www.gov.uk/chemical-risks-to-human-health/asbestos",
        "Asbestos: uses, in everyday life, what to do if you find it",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Health Security Agency and link to GOV.UK.",
        local_note=(
            "UK health guidance. Asbestos may be in homes built before "
            "2000; check your local council advice and use trained help."
        ),
        topics=[
            "scavenging-hazard-building-materials",
            "scavenging-hazard-walkaway",
        ],
    ),
    _card(
        "govuk-lead",
        "Lead",
        "UK Health Security Agency (GOV.UK)",
        "Sources of lead such as old lead paint, lead flashing and lead-acid batteries, health effects, and when to contact the local council for disposal advice.",
        "https://www.gov.uk/chemical-risks-to-human-health/lead",
        "Lead: uses of lead, lead in paint, exposure risks and disposal",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Health Security Agency and link to GOV.UK.",
        local_note=(
            "UK health guidance. Check your local council hazardous waste "
            "advice and keep old painted surfaces intact."
        ),
        topics=["scavenging-hazard-building-materials"],
    ),
    _card(
        "govuk-lpg",
        "Liquefied petroleum gas (LPG)",
        "UK Health Security Agency (GOV.UK)",
        "LPG uses and health effects, storing cylinders upright in a ventilated place away from ignition, and returning unwanted cylinders to the supplier.",
        "https://www.gov.uk/chemical-risks-to-human-health/liquefied-petroleum-gas-lpg",
        "LPG: uses, exposure, storing and disposing of cylinders",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Health Security Agency and link to GOV.UK.",
        local_note=(
            "UK health guidance. Check your local gas supplier and "
            "hazardous waste rules before moving a cylinder."
        ),
        topics=["scavenging-hazard-chemicals-tanks-mold"],
    ),
    _card(
        "govuk-hazardous-waste",
        "Hazardous waste",
        "UK Environment Agency and Defra (GOV.UK)",
        "What counts as hazardous waste, such as asbestos, chemicals, batteries, solvents, oils and equipment containing ozone-depleting substances, and the duty of care for handling it.",
        "https://www.gov.uk/dispose-hazardous-waste",
        "Hazardous waste: overview and duty of care",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Environment Agency and Defra and link to GOV.UK.",
        local_note=(
            "UK waste guidance for England. Check your local council "
            "hazardous waste collection rules before disposing of anything."
        ),
        topics=[
            "scavenging-hazard-walkaway",
            "scavenging-sort-and-store",
            "scavenging-identify-materials",
            "scavenging-recycling-capstone",
        ],
    ),
    _card(
        "govuk-batteries-electrical-waste",
        "Consumer products: recycling batteries and electrical waste",
        "UK Office for Product Safety and Standards (GOV.UK)",
        "How to recycle household batteries and electrical products: look for the crossed-out wheelie bin symbol, tape lithium battery terminals and use collection points.",
        "https://www.gov.uk/guidance/consumer-products-recycling-batteries-and-electrical-waste",
        "Recycling batteries and recycling electrical products",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Office for Product Safety and Standards and link to GOV.UK.",
        local_note=(
            "UK consumer waste guidance. Check your local collection point "
            "and rules before taking batteries or electricals."
        ),
        topics=[
            "scavenging-hazard-batteries",
            "scavenging-hazard-e-waste",
            "scavenging-sort-and-store",
            "scavenging-test-before-reuse",
            "scavenging-upcycle-plan",
        ],
    ),
    _card(
        "govuk-weee-classify",
        "Waste electrical and electronic equipment (WEEE): how to classify",
        "UK Environment Agency and Defra (GOV.UK)",
        "Hazardous parts in waste electricals, including capacitors, batteries, coolants and cathode ray tubes, and when items must go to a permitted recycling route.",
        "https://www.gov.uk/guidance/waste-electrical-and-electronic-equipment-weee-how-to-classify",
        "Hazardous substances in waste electricals; fridges, freezers and air-conditioning units",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Environment Agency and Defra and link to GOV.UK.",
        local_note=(
            "UK waste guidance. Check your local council or recycling "
            "centre rules before handling electrical or cooling equipment."
        ),
        topics=[
            "scavenging-hazard-capacitors-refrigerants",
            "scavenging-hazard-e-waste",
        ],
    ),
    _card(
        "govuk-recovering-ods",
        "Recovering ODS from equipment",
        "UK Environment Agency and Defra (GOV.UK)",
        "Ozone-depleting substances in refrigeration, air-conditioning and heat-pump equipment must be recovered by a qualified technician and sent to a licensed facility.",
        "https://www.gov.uk/guidance/recovering-ods-from-equipment",
        "Recovering ODS from equipment: who can recover it and how",
        "Crown copyright. Usually available under the Open Government Licence v3.0; check the page for exceptions, logos and third-party items.",
        "Credit the UK Environment Agency and Defra and link to GOV.UK.",
        local_note=(
            "UK waste guidance. Keep refrigerant circuits sealed, check "
            "local rules and leave recovery to a qualified technician."
        ),
        topics=["scavenging-hazard-capacitors-refrigerants"],
    ),
    _card(
        "recyclenow-electricals",
        "Electrical items",
        "WRAP / Recycle Now (UK)",
        "Which electrical items can be recycled, what counts as waste electrical equipment and where to find local recycling points.",
        "https://www.recyclenow.com/recycle-an-item/electrical-items",
        "Electrical items: recycle at home, recycle out of home and accepted items",
        "WRAP/Recycle Now text is copyrighted; link to the page and write OffGrid's own summary with credit.",
        "Credit WRAP and Recycle Now and link to recyclenow.com.",
        local_note=(
            "UK electrical recycling guidance. Check your own local "
            "collection rules and recycling points first."
        ),
        topics=[
            "scavenging-hazard-e-waste",
            "scavenging-test-before-reuse",
            "scavenging-identify-materials",
            "scavenging-reuse-pathways",
            "scavenging-upcycling-project",
        ],
    ),
    _card(
        "recyclenow-batteries",
        "Batteries",
        "WRAP / Recycle Now (UK)",
        "Which household and battery-pack batteries can be recycled, where to take them and how to find local battery collection points.",
        "https://www.recyclenow.com/recycle-an-item/batteries",
        "Batteries: recycle at home, recycle out of home and accepted types",
        "WRAP/Recycle Now text is copyrighted; link to the page and write OffGrid's own summary with credit.",
        "Credit WRAP and Recycle Now and link to recyclenow.com.",
        local_note=(
            "UK battery recycling guidance. Check your own local "
            "collection rules and recycling points first."
        ),
        topics=[
            "scavenging-hazard-batteries",
            "scavenging-sort-and-store",
        ],
    ),
    _card(
        "nhsinform-damp-mould",
        "Damp and mould indoors",
        "NHS inform (NHS Scotland)",
        "Health effects of damp and mould, who is most sensitive, finding the source of moisture and cleaning small mould patches safely with gloves, a face mask and ventilation.",
        "https://www.nhsinform.scot/healthy-living/indoor-health/damp-and-mould-indoors",
        "Damp and mould indoors: health effects and how to remove damp or mould",
        "NHS inform content is copyrighted; link to the page and write OffGrid's own summary with credit. Check the page for terms.",
        "Credit NHS inform and link to nhsinform.scot. Do not use NHS logos.",
        local_note=(
            "Scottish health guidance. Check your local public-health "
            "advice and housing service for damp or mould problems."
        ),
        topics=[
            "scavenging-clean-decontaminate",
            "scavenging-hazard-chemicals-tanks-mold",
        ],
    ),
    _card(
        "recycleyourelectricals-repair",
        "Repair electronics",
        "Recycle Your Electricals (UK campaign)",
        "Why repairing electricals saves money and waste, and how to find a repair option near you or a repair directory.",
        "https://recycleyourelectricals.org.uk/repair-electronics/",
        "Repair electronics: fix electronics near me",
        "© Material Focus / Recycle Your Electricals. Personal study and attribution only; link to the page and write OffGrid's own summary with credit.",
        "Credit Recycle Your Electricals and link to recycleyourelectricals.org.uk.",
        local_note=(
            "UK electrical reuse guidance. Check your local repair options "
            "and the product manual before opening a device."
        ),
        topics=[
            "scavenging-reuse-pathways",
            "scavenging-upcycling-project",
            "scavenging-upcycle-plan",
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
    # Cap at six cards per topic so every lesson stays easy to read.
    return [_strip_topic_list(card) for card in cards[:6]]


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
