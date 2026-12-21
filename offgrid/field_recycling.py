"""Shared hazard provenance, recycling guidance, and scavenging options.

This module backs two Field tools:

* the Scavenger's parts library (``field_parts``), which needs one complete
  hazard flag per hazard with a plain why, how to spot it, protective gear,
  safe handling, cleaning, testing and storage, a do-not-use line, and a
  proper disposal line;
* the Repair companion (``field_repair``), which adds reuse, salvage, recycle
  and buy-new choices to every repair flow.

Rules kept everywhere here:

* Every hazard claim names an official source in :data:`SOURCES`.  OffGrid
  does not invent numeric thresholds or local waste rules.
* Local recycling and disposal rules differ by place.  The guidance teaches the
  reader what to ask their local waste authority; it never pretends to know the
  local rule.
* Disposal is named as the correct answer when reuse or salvage would be
  unsafe.
* Hazard claims and their sources travel with exported entries as provenance.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

HAZARD_SCHEMA_VERSION = 2
RULESET_ID = "offgrid-hazard-rules/2"

LOCAL_RULES_NOTE = (
    "OffGrid does not know your local waste rules. Rules differ by city, "
    "county, state and country. Check with your local solid waste agency, "
    "transfer station or household hazardous waste site before you put "
    "anything out."
)

LOCAL_RULES_QUESTIONS: Tuple[str, ...] = (
    "Where do I take this item in my area (household hazardous waste site, "
    "battery or electronics recycler, scrap yard, or retailer take-back)?",
    "Does my area require this item to be kept out of the household trash "
    "and curbside recycling?",
    "Does my area have a pickup event or a limit on how much I can bring at "
    "one time?",
    "Does my area require an item to be whole, taped, bagged or labelled?",
)

# Every URL below was checked against the official publisher.  Keep the
# publisher and title with the URL so a reader can find the claim again.
SOURCES: Dict[str, Dict[str, str]] = {
    "epa-liion-faq": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Frequent Questions on Lithium-Ion Batteries",
        "url": "https://www.epa.gov/recycle/frequent-questions-lithium-ion-batteries",
        "supports": (
            "Lithium-ion batteries should not go in household garbage or "
            "curbside recycling bins; tape terminals with non-conductive tape "
            "or bag each battery and take it to a battery recycler or "
            "household hazardous waste collection point."
        ),
    },
    "epa-battery-tip-sheet": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Battery Collection Tip Sheet: Safely Collecting and Managing Single-Use Lithium Batteries",
        "url": "https://www.epa.gov/electronics-batteries-management/battery-collection-tip-sheet-safely-collecting-and-managing-single",
        "supports": (
            "Do not try to remove batteries that are not designed for easy "
            "removal; tape battery terminals or bag each battery; damaged or "
            "swollen batteries need careful handling and escalation to "
            "emergency services when they are hot, smoking or hissing."
        ),
    },
    "epa-liion-storage": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Lithium-Ion Battery Recycling Frequently Asked Questions",
        "url": "https://www.epa.gov/hw/lithium-ion-battery-recycling-frequently-asked-questions",
        "supports": (
            "Keep batteries in climate-controlled, ventilated spaces; store "
            "damaged or recalled batteries separately from good batteries and "
            "away from other flammable material when possible."
        ),
    },
    "epa-608-certification": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Section 608 Technician Certification Requirements",
        "url": "https://www.epa.gov/section608/section-608-technician-certification-requirements",
        "supports": (
            "Technicians who maintain, service, repair or dispose of equipment "
            "that could release refrigerants into the atmosphere must be "
            "certified under Section 608 of the Clean Air Act."
        ),
    },
    "epa-608-recovery": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Refrigerant Recovery and Recycling Equipment Certification",
        "url": "https://www.epa.gov/section608/refrigerant-recovery-and-recycling-equipment-certification",
        "supports": (
            "Refrigerant recovery and recycling equipment must meet EPA "
            "requirements under Section 608 regulations (40 CFR Part 82, "
            "Subpart F)."
        ),
    },
    "epa-lead-rrp-contractors": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Renovation, Repair and Painting Program: Contractors",
        "url": "https://www.epa.gov/lead/renovation-repair-and-painting-program-contractors",
        "supports": (
            "The Lead Renovation, Repair and Painting (RRP) Rule covers work "
            "that disturbs painted surfaces in pre-1978 housing and "
            "child-occupied facilities and requires certified firms and "
            "lead-safe work practices."
        ),
    },
    "epa-lead-rrp-work": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Renovation, Repair and Painting Program: Work Practices",
        "url": "https://www.epa.gov/lead/renovation-repair-and-painting-program-work-practices",
        "supports": (
            "Lead-safe work practices minimize dust and debris, keep it inside "
            "the work area, and require cleaning of the work area."
        ),
    },
    "epa-asbestos": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Protect Your Family from Exposures to Asbestos",
        "url": "https://www.epa.gov/asbestos/protect-your-family-exposures-asbestos",
        "supports": (
            "You generally cannot tell whether a material contains asbestos by "
            "looking at it; if in doubt, treat it as asbestos and leave it "
            "alone. Damaged material may release fibers; repair or removal "
            "should be done by trained and accredited professionals."
        ),
    },
    "epa-mercury-products": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Mercury in Consumer Products",
        "url": "https://www.epa.gov/mercury/mercury-consumer-products",
        "supports": (
            "Products that contain mercury should be properly disposed of at "
            "household hazardous waste collection centers; recycling keeps "
            "mercury out of landfills and incinerators."
        ),
    },
    "epa-mercury-bulbs": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Recycling and Disposal of CFLs and Other Bulbs that Contain Mercury",
        "url": "https://www.epa.gov/cfl/recycling-and-disposal-cfls-and-other-bulbs-contain-mercury",
        "supports": (
            "EPA recommends local recycling for CFLs, fluorescent bulbs and "
            "other mercury-containing bulbs; some states and localities "
            "prohibit putting them in the trash or require recycling."
        ),
    },
    "epa-hhw": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Household Hazardous Waste (HHW)",
        "url": "https://www.epa.gov/hw/household-hazardous-waste-hhw",
        "supports": (
            "Leftover household products that can catch fire, react, explode, "
            "or are corrosive or toxic need special care; many communities "
            "have household hazardous waste collection programs."
        ),
    },
    "epa-crt-stewardship": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Regulations for Electronics Stewardship",
        "url": "https://www.epa.gov/smm-electronics/regulations-electronics-stewardship",
        "supports": (
            "CRT funnel glass generally contains enough lead to be regulated "
            "as hazardous waste when disposed; state electronics laws vary."
        ),
    },
    "epa-ewaste-demolition": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Electronic Waste and Demolition",
        "url": "https://www.epa.gov/large-scale-residential-demolition/electronic-waste-and-demolition",
        "supports": (
            "Older TVs and monitors with cathode ray tubes contain lead and "
            "may require special handling; check with your local solid waste "
            "district for drop-off locations or collection events."
        ),
    },
    "osha-compressed-gas": {
        "publisher": "Occupational Safety and Health Administration (OSHA)",
        "title": "1910.101 Compressed gases (general requirements)",
        "url": "https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.101",
        "supports": (
            "Compressed gas cylinders must be inspected for safe condition, and "
            "in-plant handling, storage and use must follow Compressed Gas "
            "Association guidance."
        ),
    },
    "osha-1910-147": {
        "publisher": "Occupational Safety and Health Administration (OSHA)",
        "title": "1910.147 The control of hazardous energy (lockout/tagout)",
        "url": "https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.147",
        "supports": (
            "Energy sources must be isolated and stored energy released or "
            "restrained before service or maintenance can be done safely."
        ),
    },
    "osha-1910-333": {
        "publisher": "Occupational Safety and Health Administration (OSHA)",
        "title": "1910.333 Selection and use of work practices",
        "url": "https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.333",
        "supports": (
            "Stored electric energy that could endanger a person must be "
            "released; capacitors must be discharged and treated as energized "
            "when handled."
        ),
    },
    "cdc-flood-ppe": {
        "publisher": "CDC / National Institute for Occupational Safety and Health (NIOSH)",
        "title": "Guidance on Personal Protective Equipment and Clothing for Flood Cleanup Workers",
        "url": "https://archive.cdc.gov/www_cdc_gov/niosh/topics/emres/ppe-flood.html",
        "supports": (
            "Flood cleanup workers should use waterproof boots, heavy "
            "cut-resistant waterproof gloves, eye protection and protective "
            "clothing; NIOSH-approved respirators may be needed for mold or "
            "other hazards."
        ),
    },
    "cdc-mold-tips": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "8 Tips to Clean up Mold",
        "url": "https://www.cdc.gov/natural-disasters/psa-toolkit/8-tips-to-cleanup-mold.html",
        "supports": (
            "Wear gloves, a mask and goggles for mold cleanup; items wet with "
            "flood water that cannot be cleaned and dried completely should be "
            "taken outside; do not mix cleaning products."
        ),
    },
    "cdc-mold-guide": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Homeowner's and Renter's Guide to Mold Cleanup After Disasters",
        "url": "https://www.cdc.gov/mold-health/communication-resources/guide-to-mold-cleanup.html",
        "supports": (
            "Use an N-95 respirator at minimum, goggles and protective gloves "
            "for mold cleanup; people with breathing problems or weakened "
            "immune systems should stay away from moldy sites."
        ),
    },
    "nrc-smoke-detectors": {
        "publisher": "U.S. Nuclear Regulatory Commission (NRC)",
        "title": "Backgrounder on Smoke Detectors",
        "url": "https://www.nrc.gov/regulations-legislation/fact-sheets-brochures/backgrounder-on-smoke-detectors",
        "supports": (
            "Ionization smoke detectors use very small amounts of radioactive "
            "material, most often americium-241, sealed inside the detector."
        ),
    },
    "epa-americium-smoke": {
        "publisher": "U.S. Environmental Protection Agency (EPA)",
        "title": "Americium in Ionization Smoke Detectors",
        "url": "https://www.epa.gov/radtown/americium-ionization-smoke-detectors",
        "supports": (
            "Do not tamper with ionization smoke detectors, because it could "
            "damage the shielding around the radioactive source; follow local "
            "disposal or recycling options."
        ),
    },
    "cdc-co": {
        "publisher": "Centers for Disease Control and Prevention (CDC)",
        "title": "Carbon Monoxide (CO) Poisoning Prevention",
        "url": "https://www.cdc.gov/carbon-monoxide/about/index.html",
        "supports": (
            "Carbon monoxide is an invisible, odorless gas that can kill; never "
            "run a generator or other fuel-burning device indoors or in an "
            "enclosed space."
        ),
    },
    "cpsc-generator": {
        "publisher": "U.S. Consumer Product Safety Commission (CPSC)",
        "title": "Portable Generator Safety Alert",
        "url": "https://www.cpsc.gov/s3fs-public/5123_SafetyAlert_PortableGenerators_102021.pdf",
        "supports": (
            "Portable generators must be used outdoors only, away from doors, "
            "windows and vents, because of carbon monoxide poisoning risk."
        ),
    },
}


def source_record(source_id: str) -> Dict[str, str]:
    """Return one verified source record with provenance fields."""
    try:
        row = SOURCES[source_id]
    except KeyError:
        raise KeyError(f"unknown hazard source: {source_id}") from None
    return {
        "id": source_id,
        "publisher": row["publisher"],
        "title": row["title"],
        "url": row["url"],
        "supports": row["supports"],
    }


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


def source_label(source_ids: Sequence[str]) -> str:
    """One plain line naming the publisher and title of the first source."""
    rows = source_records(source_ids)
    if not rows:
        return ""
    first = rows[0]
    return f"{first['publisher']}, {first['title']} ({first['url']})"


# ---------------------------------------------------------------------------
# hazard detection for free text (repair flow and recycling)
# ---------------------------------------------------------------------------
_TEXT_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    (
        "lithium-battery",
        re.compile(
            r"\b(?:lithium|li[-\s]?ion|li[-\s]?po|pouch\s+cell|battery\s+pack|power\s?bank)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "battery",
        re.compile(r"\b(?:lead[-\s]?acid|car\s+battery|batter(?:y|ies))\b", re.IGNORECASE),
    ),
    (
        "refrigerant",
        re.compile(
            r"\b(?:refrigerant|freon|air\s+condition(?:er|ing)|a/c\s+unit|ac\s+unit|"
            r"refrigerator|fridge|freezer|heat\s+pump|sealed\s+system)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "capacitor",
        re.compile(
            r"\b(?:capacitor|microwave|inverter|ups|power\s+supply|ballast|"
            r"amplifier|flash\s+unit)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "crt",
        re.compile(r"\b(?:crt|cathode\s+ray|tv\s+tube|television|old\s+monitor)\b", re.IGNORECASE),
    ),
    (
        "ewaste",
        re.compile(
            r"\b(?:e-?waste|electronics|circuit\s+board|motherboard|laptop|"
            r"computer|tablet|cell\s+phone|smartphone|charger|power\s+adapter|"
            r"printer|router|cable\s+box|game\s+console|battery\s+charger|"
            r"microwave|television|\btv\b|monitor)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "fuel-gas",
        re.compile(
            r"\b(?:propane|butane|lpg|natural\s+gas|gas\s+(?:tank|canister|cylinder|"
            r"line|valve|bottle|can|leak|smell|stove|water\s+heater|fireplace)|"
            r"fuel\s+(?:tank|line|pump|can|bottle)|gasoline|petrol|kerosene|"
            r"diesel|bong\s+barrel)\b|\b(?:smell|smells|smelling)\s+(?:of\s+)?gas\b|"
            r"\brotten\s+egg\s+smell\b",
            re.IGNORECASE,
        ),
    ),
    (
        "compressed-gas",
        re.compile(
            r"\b(?:compressed\s+(?:gas|air)|air\s+(?:tank|cylinder)|co2|oxygen\s+"
            r"(?:tank|cylinder)|nitrous|pressure\s+vessel|pressuri[sz]ed\s+"
            r"(?:tank|cylinder|line)|hydraulic|pneumatic)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "asbestos",
        re.compile(
            r"\b(?:asbestos|popcorn\s+ceiling|pipe\s+wrap|old\s+insulation)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "lead-paint",
        re.compile(
            r"\b(?:lead[-\s]?paint|lead\s+pipe|lead\s+solder|old\s+paint|"
            r"painted\s+surface)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "mercury",
        re.compile(
            r"\b(?:mercury|fluorescent|cfl|compact\s+fluorescent|hid\s+lamp|"
            r"old\s+thermostat|thermometer)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "smoke-detector",
        re.compile(r"\b(?:smoke\s+(?:detector|alarm)|ionization|americium)\b", re.IGNORECASE),
    ),
    (
        "sharps",
        re.compile(
            r"\b(?:sharps?|broken\s+glass|glass\s+shards?|needles?|syringe|razor|"
            r"bent\s+disc|broken\s+part)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "mold-contamination",
        re.compile(
            r"\b(?:mold|mould|sewage|black\s+water|grey\s+water|flood\s+water|"
            r"contaminated|raw\s+sewage)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "mains-voltage",
        re.compile(
            r"\b(?:mains|high[-\s]?voltage|120\s?v|230\s?v|240\s?v|breaker\s+panel|"
            r"service\s+panel|house\s+wiring|distribution\s+board|outlets?|live\s+wire|"
            r"shocked?\s+me|electric\s+shock|sparking)\b|"
            r"\bcords?\b[^.]{0,30}\b(?:frayed|cracked|damaged|cut|bare|hot|"
            r"melted|sparking)\b|"
            r"\b(?:frayed|cracked|damaged|melted|sparking)\b[^.]{0,30}"
            r"\b(?:cord|plug|socket|outlet)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "unknown-chemical",
        re.compile(
            r"\b(?:unlabeled|unknown\s+(?:liquid|chemical|substance|jug|bottle|can|"
            r"powder)|solvent|paint\s+thinner|pesticide|antifreeze|drain\s+cleaner|"
            r"chemical\s+smell)\b",
            re.IGNORECASE,
        ),
    ),
)


def detect_hazard_ids(text: str) -> List[str]:
    """Return hazard ids that match *text* using the shared keyword rules."""
    value = str(text or "")
    found: List[str] = []
    for hazard_id, pattern in _TEXT_PATTERNS:
        if hazard_id in found:
            continue
        if pattern.search(value):
            found.append(hazard_id)
    return found


# ---------------------------------------------------------------------------
# recycling guidance
# ---------------------------------------------------------------------------
_SORTING: Dict[str, Tuple[str, ...]] = {
    "lithium-battery": (
        "Tape the battery terminals with non-conductive tape, or put each battery in its own plastic bag.",
        "Do not put lithium batteries in household trash or curbside recycling; take them to a battery recycler or household hazardous waste site.",
        "Keep damaged, swollen, hot or leaking batteries separate from good batteries and away from anything that can burn.",
    ),
    "battery": (
        "Keep batteries separate from other recyclables and protect the terminals from touching metal.",
        "Take batteries to a battery recycler or household hazardous waste site; check local rules for lead-acid batteries.",
    ),
    "refrigerant": (
        "Keep the appliance or system whole. Do not cut, puncture or open the refrigerant circuit.",
        "A certified technician must recover the refrigerant before the unit is scrapped; use an appliance recycler or scrap yard that accepts sealed systems.",
    ),
    "capacitor": (
        "Keep the appliance or circuit board whole. Do not remove capacitors or power supplies yourself.",
        "Take it to an electronics recycler or household hazardous waste site.",
    ),
    "crt": (
        "Keep the glass tube in its case. Do not break or remove it.",
        "Take the whole unit to an electronics recycler or household hazardous waste site; CRT glass is managed as hazardous waste in many places.",
    ),
    "ewaste": (
        "Keep electronics whole. Remove a battery only when the maker designed it to be removed without tools; otherwise leave it in place.",
        "Take electronics to an electronics recycler, retailer take-back or household hazardous waste site, not curbside recycling.",
    ),
    "fuel-gas": (
        "Keep the container closed, upright and away from flames and sparks. Do not pour the contents down a drain or mix fuels.",
        "Take leftover fuel or gas containers to a household hazardous waste site. A gas cylinder or line needs a gas supplier or qualified technician.",
    ),
    "compressed-gas": (
        "Keep the valve closed and the cylinder upright. Do not drop, dent, heat or remove the valve.",
        "Return the cylinder to a gas supplier or take it to a hazardous waste site that accepts cylinders.",
    ),
    "asbestos": (
        "Leave suspected asbestos material whole and sealed. Do not break, cut, sand, sweep or vacuum it dry.",
        "Use a trained asbestos professional for removal; ask your local waste authority where sealed material is accepted.",
    ),
    "lead-paint": (
        "Keep painted debris contained and sealed. Do not sand, scrape or burn it.",
        "Check with your local waste authority before disposal; work that disturbs paint in pre-1978 housing needs lead-safe practices or a certified firm.",
    ),
    "mercury": (
        "Keep the item whole. Do not break it or remove the mercury.",
        "Take intact mercury-containing items and bulbs to a household hazardous waste site or mercury recycler; some areas prohibit trash disposal.",
    ),
    "smoke-detector": (
        "Keep the detector whole and do not tamper with it.",
        "Follow local rules: some communities collect smoke detectors for recycling, and household disposal may be allowed; ask your waste authority.",
    ),
    "sharps": (
        "Put sharp pieces in a rigid, labeled container with a lid.",
        "Check local rules for sharps and broken glass disposal; keep it out of loose trash.",
    ),
    "mold-contamination": (
        "Bag contaminated material before it leaves the area. Do not dry-sweep or shake it.",
        "Items wet with flood water that cannot be cleaned and dried completely should be taken outside for disposal. Check local rules for moldy debris.",
    ),
    "mains-voltage": (
        "Do not disassemble the item. Keep cords and plugs attached and untangled.",
        "Take electrical appliances and wiring to an electronics recycler or household hazardous waste site.",
    ),
    "unknown-chemical": (
        "Keep the container sealed and upright. Do not open it, sniff it, empty it or mix it with anything.",
        "Take unknown or unlabeled chemicals to a household hazardous waste site; if it leaks, call your local hazmat or waste authority.",
    ),
}

_DECONTAMINATION: Dict[str, Tuple[str, ...]] = {
    "default": (
        "Wash your hands with soap and water after handling the item.",
        "Clean tools and the work surface before you use them again.",
    ),
    "lithium-battery": (
        "Do not touch a swollen, hot or leaking battery with bare hands; if it is smoking or hot, move away and call emergency services.",
        "Wash your hands after handling any damaged battery.",
    ),
    "battery": (
        "Wear gloves if the case looks wet or crusty, and wash your hands afterward.",
        "If acid leaked, do not touch it; keep people and pets away and get advice from a hazardous waste site.",
    ),
    "fuel-gas": (
        "Wear gloves and eye protection if there is any residue on the outside of the container.",
        "If fuel spills, move away from ignition sources and follow local spill guidance; do not wash fuel down a drain.",
    ),
    "unknown-chemical": (
        "Wear gloves and eye protection if the outside is wet or stained; do not sniff or touch the contents.",
        "If the container leaks, isolate the area and call your local hazmat or waste authority.",
    ),
    "mold-contamination": (
        "Wear gloves, eye protection and at least a NIOSH-approved N-95 respirator; wash hands, face and clothing after cleanup.",
        "Do not mix cleaning products, including bleach and ammonia.",
    ),
    "asbestos": (
        "Do not handle damaged material. If you disturb anything that may contain asbestos, stop, close the area and call a trained professional.",
    ),
    "lead-paint": (
        "Wear gloves and a respirator if you must move painted debris; wash hands and face before eating, drinking or smoking.",
        "Use lead-safe practices: contain dust, keep it inside the work area and clean the area when done.",
    ),
    "mercury": (
        "Do not touch mercury beads or vacuum them. Ventilate the room and follow local mercury spill guidance.",
    ),
    "sharps": (
        "Wear cut-resistant gloves and eye protection; put sharp pieces in a rigid, labeled container.",
    ),
}

_DISPOSAL_IS_CORRECT: Dict[str, Tuple[str, ...]] = {
    "default": (
        "Disposal through household hazardous waste or a certified recycler is the correct answer when an item is damaged, leaking, swollen, burned, corroded or of unknown origin.",
        "Disposal (or professional repair) is the correct answer when repair would release hazardous dust, fibers, refrigerant or stored electric charge.",
    ),
    "lithium-battery": (
        "Disposal through a battery recycler or hazardous waste site is the correct answer for a swollen, punctured, wet, hot or damaged lithium battery. Do not reuse or salvage it.",
    ),
    "refrigerant": (
        "Certified recovery before scrapping is the correct answer. Do not release or top up refrigerant yourself.",
    ),
    "asbestos": (
        "Professional removal or leaving it sealed in place is the correct answer. Reuse or salvage of damaged material is never safe.",
    ),
    "mold-contamination": (
        "Disposal is the correct answer for soft items that stayed wet with flood water and cannot be cleaned and dried completely.",
    ),
    "unknown-chemical": (
        "Hazardous waste collection is the correct answer. Do not reuse the container for food or water.",
    ),
}


def recycling_guidance(
    hazard_ids: Sequence[str] = (), *, item: str = ""
) -> Dict[str, Any]:
    """Return sorting, decontamination, local-rule and disposal guidance."""
    ids = [str(value) for value in hazard_ids]
    sorting: List[str] = [
        "Sort by what it is and what condition it is in: reusable items, clean scrap, and hazardous items each go in separate piles.",
        "Keep hazardous items out of household trash and curbside recycling unless your local authority says otherwise.",
    ]
    decon: List[str] = list(_DECONTAMINATION["default"])
    disposal: List[str] = list(_DISPOSAL_IS_CORRECT["default"])
    sources: List[str] = []
    for hazard_id in ids:
        for line in _SORTING.get(hazard_id, ()):
            if line not in sorting:
                sorting.append(line)
        for line in _DECONTAMINATION.get(hazard_id, ()):
            if line not in decon:
                decon.append(line)
        for line in _DISPOSAL_IS_CORRECT.get(hazard_id, ()):
            if line not in disposal:
                disposal.append(line)
        for pattern_id, source_ids in _HAZARD_SOURCES.items():
            if pattern_id == hazard_id:
                for source_id in source_ids:
                    if source_id not in sources:
                        sources.append(source_id)
    if not sources:
        sources.append("epa-hhw")
    return {
        "item": str(item or ""),
        "hazard_ids": ids,
        "sorting": sorting,
        "decontamination": decon,
        "local_rules": {
            "note": LOCAL_RULES_NOTE,
            "questions": list(LOCAL_RULES_QUESTIONS),
        },
        "disposal_is_correct": disposal,
        "sources": source_records(sources),
    }


_HAZARD_SOURCES: Dict[str, Tuple[str, ...]] = {
    "lithium-battery": ("epa-liion-faq", "epa-battery-tip-sheet", "epa-liion-storage"),
    "battery": ("epa-hhw", "epa-battery-tip-sheet"),
    "refrigerant": ("epa-608-certification", "epa-608-recovery"),
    "capacitor": ("osha-1910-147", "osha-1910-333"),
    "crt": ("epa-crt-stewardship", "epa-ewaste-demolition"),
    "ewaste": ("epa-ewaste-demolition", "epa-hhw"),
    "fuel-gas": ("epa-hhw", "cdc-co"),
    "compressed-gas": ("osha-compressed-gas",),
    "asbestos": ("epa-asbestos",),
    "lead-paint": ("epa-lead-rrp-contractors", "epa-lead-rrp-work"),
    "mercury": ("epa-mercury-products", "epa-mercury-bulbs"),
    "smoke-detector": ("nrc-smoke-detectors", "epa-americium-smoke"),
    "sharps": ("cdc-flood-ppe", "cdc-mold-tips"),
    "mold-contamination": ("cdc-mold-tips", "cdc-mold-guide", "cdc-flood-ppe"),
    "mains-voltage": ("osha-1910-333", "osha-1910-147"),
    "unknown-chemical": ("epa-hhw",),
}


# ---------------------------------------------------------------------------
# scavenging / recycling options for every repair flow
# ---------------------------------------------------------------------------
_STOP_NOW = (
    "Stop and get help if there is smoke, heat, hissing, a gas smell, sparks, "
    "a shock, or someone is hurt."
)

_REUSE: Dict[str, Dict[str, Any]] = {
    "bicycle": {
        "safety": "Reuse the bicycle only after the tire holds air, the wheel is tight and the brakes stop the bike.",
        "procedure": [
            "Spin the wheel and check it is centered and every lever or nut is tight.",
            "Check the tire pressure against the label on the sidewall and test the brakes at walking speed in a safe place.",
            "Recheck the repair after the first short ride.",
        ],
        "stop": [
            "Stop and get help if the tire splits, the rim is cracked or bent, or the brakes still feel weak.",
            "Do not ride in traffic until the repair passes these checks.",
        ],
    },
    "furniture": {
        "safety": "Reuse the furniture only if the joint holds and the item does not wobble.",
        "procedure": [
            "Rock the item gently by hand and check every joint and fastener.",
            "Sit or lean on it only after it feels steady.",
            "Keep the repair within what the furniture is meant to hold.",
        ],
        "stop": [
            "Stop and get help if a leg or frame member is cracked, split or punky.",
            "Do not use a repaired chair or shelf as a ladder or step stool.",
        ],
    },
    "textile": {
        "safety": "Reuse the item after the seam or zipper holds and the item is clean.",
        "procedure": [
            "Tug the repair gently to check it holds.",
            "Wash the item as its care label directs before wearing or using it again.",
        ],
        "stop": [
            "Stop and get help if the fabric is torn around the repair or the item was wet with flood water and cannot be cleaned.",
        ],
    },
    "lamp": {
        "safety": "Reuse the lamp only with an undamaged cord, plug and socket and the correct bulb.",
        "procedure": [
            "Leave the lamp unplugged while you fit the bulb and shade.",
            "Check the cord, plug and socket for cracks, heat marks or exposed wire before plugging it in.",
            "Test it on a dry surface and unplug it at once if it buzzes, smells hot or flickers.",
        ],
        "stop": [
            "Do not reuse a lamp with a damaged, hot or taped cord, plug or socket.",
            "Stop and get help for burning smells, sparks or shocks.",
        ],
    },
    "plumbing_drip": {
        "safety": "Reuse the sink or tap only after the fitting stays dry with the water running and then off.",
        "procedure": [
            "Open the tap gently and watch the fitting for drips.",
            "Tighten only by hand; do not force plastic or old metal fittings.",
            "Dry the area and check again after a few minutes.",
        ],
        "stop": [
            "Stop and get help if water is near an outlet, panel or cord, or if you need to cut pipe or open a gas water heater.",
        ],
    },
}

_SALVAGE: Dict[str, Dict[str, Any]] = {
    "bicycle": {
        "safety": "Keep only undamaged parts that you can identify. Damaged brake, rim and tire parts are not safe to reuse.",
        "procedure": [
            "Keep the old inner tube for patch material, good nuts and bolts, and any tire with good tread and no cuts.",
            "Wipe parts dry and label the box with what they came from.",
            "Wrap sharp or damaged metal and take it for scrap metal recycling.",
        ],
        "stop": [
            "Do not reuse a bent rim, split tire, damaged brake cable, leaking brake part or bent disc.",
            "Stop and get help if a part was involved in a crash and you cannot check it for cracks.",
        ],
    },
    "furniture": {
        "safety": "Keep only good hardware and sound wood. Never reuse cracked legs, failed joints or moldy wood.",
        "procedure": [
            "Sort out good screws, bolts, brackets and sound wood offcuts.",
            "Wipe dust off with a damp cloth and store the parts dry.",
            "Bag sawdust and damaged pieces for disposal.",
        ],
        "stop": [
            "Stop and get help if the wood is moldy, painted with old chipping paint, or you do not know the finish.",
            "Wear gloves and a dust mask if you sand or cut old painted wood.",
        ],
    },
    "textile": {
        "safety": "Fabric scraps and good buttons or zipper pulls are safe to keep when clean. Contaminated fabric is not.",
        "procedure": [
            "Cut away the damaged part and keep clean fabric for patches or rags.",
            "Keep good buttons, snaps and zipper pulls in a small box.",
            "Wash reusable fabric before storing it.",
        ],
        "stop": [
            "Do not keep fabric that was wet with flood water, sewage or chemicals if it cannot be washed clean.",
            "Stop and get help if you are unsure what stained the fabric.",
        ],
    },
    "lamp": {
        "safety": "A shade, an undamaged bulb or a socket checked by a qualified person may be kept. Never keep a damaged cord, plug or socket.",
        "procedure": [
            "Keep the shade and any unbroken bulb that matches a lamp you still use.",
            "Keep the socket only if a qualified person checks it; otherwise leave it on the lamp for e-waste recycling.",
            "Take the rest of the lamp to an electronics recycler.",
        ],
        "stop": [
            "Do not take apart a lamp with a damaged cord or socket.",
            "Fluorescent or CFL bulbs contain mercury: do not break them and take them to household hazardous waste.",
        ],
    },
    "plumbing_drip": {
        "safety": "A washer or nut may be kept only if it is undamaged and fits the same job. Replace worn washers.",
        "procedure": [
            "Keep good nuts and washers in a dry box; note the size.",
            "For any part that touches drinking water, use a new part marked for drinking water if you are unsure what the old metal is.",
            "Wipe tools and the area dry.",
        ],
        "stop": [
            "Stop and get help if a fitting is corroded, seized, or part of a gas or main water line.",
        ],
    },
    "stop": {
        "safety": "Do not salvage parts from this item. A safety-critical hazard can cause fire, shock, poisoning, gas release or injury.",
        "procedure": [
            "Keep the item out of service and keep people and pets away.",
            "Do not open, cut or take parts from it.",
            "Let a qualified technician or hazardous waste site handle it.",
        ],
        "stop": [
            "Stop and get help if there is smoke, heat, hissing, a gas smell, sparks, a shock, or someone is hurt.",
        ],
    },
    "unknown": {
        "safety": "Do not salvage parts unless you can identify them and they are undamaged.",
        "procedure": [
            "Keep the item whole until a qualified person identifies it.",
            "Keep anything sharp, wet, hot or leaking in a closed container.",
        ],
        "stop": [
            "Stop and get help for gas, mains electricity, fuel, refrigerant, swollen batteries, mold, asbestos or structural parts.",
        ],
    },
}


def repair_options(
    kind: str,
    *,
    hazard_ids: Sequence[str] = (),
    item: str = "",
) -> List[Dict[str, Any]]:
    """Return reuse, salvage, recycle and buy-new branches with safe steps."""
    key = kind if kind in _REUSE else "unknown"
    ids = list(hazard_ids)
    guidance = recycling_guidance(ids, item=item)
    hazard_sources = guidance["sources"]
    stop_extra = _STOP_NOW

    if kind == "stop":
        reuse = {
            "id": "reuse",
            "label": "Reuse this item",
            "allowed": False,
            "recommended": "no",
            "safety": (
                "Do not reuse this item. It has a safety-critical hazard; reuse "
                "can cause fire, shock, poisoning, gas release or injury."
            ),
            "procedure": [
                "Keep the item out of service.",
                "Keep people and pets away from it.",
                "Follow the stop-and-get-help lines first.",
            ],
            "stop_and_get_help": [
                stop_extra,
                "Do not sell, give away or donate an item with a safety-critical fault.",
            ],
            "sources": hazard_sources,
        }
        salvage = {
            "id": "salvage",
            "label": "Salvage parts from it",
            "allowed": False,
            "recommended": "no",
            "safety": (
                "Do not salvage parts from this item. Taking it apart can "
                "release stored charge, gas, fuel, refrigerant, fibers or "
                "sharp pieces."
            ),
            "procedure": [
                "Do not open, cut or take parts from it.",
                "For gas, fuel or refrigerant, do not touch valves or fittings.",
                "Let a qualified technician or hazardous waste site handle it.",
            ],
            "stop_and_get_help": [
                stop_extra,
                "Stop and call a qualified technician for gas, electrical, fuel, refrigerant or structural work.",
            ],
            "sources": hazard_sources,
        }
    else:
        reuse_info = _REUSE.get(
            key,
            {
                "safety": "Reuse only if a qualified person checks it and the repair guide covers it.",
                "procedure": [
                    "Have a qualified person check the item before reuse.",
                    "Use only the exact replacement parts the product manual lists.",
                ],
                "stop": [
                    "Stop and get help if the item is safety-critical or you cannot identify it.",
                ],
            },
        )
        salvage_info = _SALVAGE.get(key) or _SALVAGE["unknown"]
        reuse = {
            "id": "reuse",
            "label": "Reuse the repaired item",
            "allowed": True,
            "recommended": "first",
            "safety": reuse_info["safety"],
            "procedure": list(reuse_info["procedure"]),
            "stop_and_get_help": list(reuse_info["stop"]),
            "sources": [],
        }
        salvage = {
            "id": "salvage",
            "label": "Salvage usable parts",
            "allowed": True,
            "recommended": "only undamaged parts",
            "safety": salvage_info["safety"],
            "procedure": list(salvage_info["procedure"]),
            "stop_and_get_help": list(salvage_info["stop"]),
            "sources": [
                source
                for source in hazard_sources
                if source["id"] in ("epa-mercury-bulbs", "epa-hhw", "epa-lead-rrp-work")
            ],
        }

    recycle = {
        "id": "recycle",
        "label": "Recycle or dispose properly",
        "allowed": True,
        "recommended": "when repair is not safe or not possible",
        "safety": (
            "Recycling is safe only when hazardous parts stay whole and local "
            "rules are followed. Disposal through hazardous waste is the "
            "correct answer for damaged, leaking or unknown items."
        ),
        "procedure": [
            "Keep the item whole where possible. Do not break it apart.",
            "Ask your local waste authority the questions below before you put anything out.",
            "Follow the sorting and decontamination steps.",
        ]
        + list(guidance["sorting"][2:4])
        + list(guidance["decontamination"][:2]),
        "stop_and_get_help": [
            stop_extra,
            "Stop and get help if an item is leaking, smoking, hot, hissing or hard to identify.",
        ],
        "local_rules": guidance["local_rules"],
        "disposal_is_correct": guidance["disposal_is_correct"],
        "sources": hazard_sources,
    }
    buy_new = {
        "id": "buy_new",
        "label": "Buy a replacement",
        "allowed": True,
        "recommended": "when repair is not safe or not possible",
        "safety": (
            "Buying new is the safe answer when repair would be unsafe or the "
            "item is safety-critical. OffGrid lists no prices and sells nothing."
        ),
        "procedure": [
            "Copy the exact model or size from the old item's label or manual.",
            "Choose a replacement that matches the label and the product manual.",
            "Check official recall lists where they apply, such as CPSC for household products or NHTSA for vehicles.",
            "Recycle or dispose of the old item by the recycle branch; do not keep unsafe parts as spares.",
        ],
        "stop_and_get_help": [
            "Stop and get help if the new item needs a gas, mains electrical or fuel connection.",
            "Have a qualified person install a fuel, gas or mains-powered replacement.",
        ],
        "sources": [],
    }
    return [reuse, salvage, recycle, buy_new]


def format_options(options: Sequence[Mapping[str, Any]]) -> List[str]:
    """Plain lines for the recycle and scavenging choices."""
    lines: List[str] = ["Scavenging and recycling options:"]
    for index, option in enumerate(options, start=1):
        lines.append(f"  {index}. {option.get('label', '')}")
        safety = str(option.get("safety") or "")
        if safety:
            lines.append(f"     Safety: {safety}")
        for step in option.get("procedure") or []:
            lines.append(f"     - {step}")
        local = option.get("local_rules")
        if isinstance(local, Mapping) and local.get("note"):
            lines.append(f"     Local rules: {local['note']}")
            for question in local.get("questions") or []:
                lines.append(f"       Ask: {question}")
        for line in option.get("disposal_is_correct") or []:
            lines.append(f"     When disposal is correct: {line}")
        for line in option.get("stop_and_get_help") or []:
            lines.append(f"     Get help: {line}")
        for source in option.get("sources") or []:
            if isinstance(source, Mapping):
                lines.append(
                    f"     Source: {source.get('publisher')}, {source.get('title')} ({source.get('url')})"
                )
    return lines
