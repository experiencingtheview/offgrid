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

from typing import Dict, List, Sequence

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
    "extension.illinois.edu",
    "ask.ifas.ufl.edu",
    "archive.cdc.gov",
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
}

# Round-five tools may cite the older verified hazard sources too.
SOURCES: Dict[str, Dict[str, str]] = {}
SOURCES.update(_HAZARD_SOURCES)
SOURCES.update(FIELD_SOURCES)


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
    "SOURCES",
    "source_line",
    "source_record",
    "source_records",
]
