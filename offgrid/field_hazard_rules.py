"""Complete hazard rules for salvaged parts.

Each rule gives a plain explanation: what the hazard is, how to recognize it,
protective equipment, safe handling, cleaning, testing and storage, a
do-not-use line, proper disposal, recycling sorting, and verified sources.

Rules are conservative keyword rules.  They are not a chemical test and not a
substitute for a qualified person.  Every source id points to an official
publisher in ``field_recycling.SOURCES``.
"""

from __future__ import annotations

from typing import Dict, Tuple

from .field_recycling import HAZARD_SCHEMA_VERSION, SOURCES, source_records

# Every rule must carry these keys with a non-empty value.
REQUIRED_FLAG_KEYS: Tuple[str, ...] = (
    "id",
    "level",
    "label",
    "why",
    "recognize",
    "handling",
    "cleaning",
    "testing",
    "storage",
    "ppe",
    "do_not_use",
    "disposal",
    "recycling",
    "sources",
)

HAZARD_RULES: Tuple[Dict[str, object], ...] = (
    {
        "id": "lithium-battery",
        "pattern": r"\blithium\b|\bli[-\s]?ion\b|\bli[-\s]?po\b|\bbattery\s+(?:pack|cell|module)s?\b|\bpower\s?bank\b",
        "label": "Lithium battery: fire risk if damaged",
        "why": "A damaged, hot, wet or swollen lithium battery can catch fire and is hard to put out. It can also vent toxic gas.",
        "recognize": "Look for swelling or a puffed case, dents, a torn wrapper, corrosion, exposed or dangling wires, hissing, heat, smoke or a sweet chemical smell.",
        "handling": "Do not puncture, crush, bend, short or open it. Keep it away from heat and metal objects. If it is swollen, hot, smoking or damaged, move away and call emergency services; do not carry it in a vehicle.",
        "cleaning": "Do not wash or wet the battery. Wipe only the outside of an intact battery with a dry cloth; wash your hands after touching any damaged battery.",
        "testing": "Do not test a swollen, wet, hot or damaged battery. Do not charge it to see if it still works. Only test an intact battery in the device it was made for.",
        "storage": "Store intact batteries cool, dry and ventilated, away from flammable material. Keep damaged or suspect batteries separate from good ones, outside living space when possible, in a non-flammable container.",
        "ppe": "Insulated gloves for a suspect battery; eye protection if the case is damaged. Do not handle a smoking or hot battery.",
        "do_not_use": "Do not use or recharge a swollen, punctured, wet, hot or damaged lithium battery, and do not use a battery with a torn wrapper.",
        "disposal": "Do not put it in household trash or curbside recycling. Tape the terminals with non-conductive tape or bag each battery alone, then take it to a battery recycler or household hazardous waste site. Check your local rules.",
        "recycling": "Sort lithium batteries into their own stream. Tape terminals with clear non-conductive tape or bag each battery separately; keep damaged batteries apart.",
        "sources": ("epa-liion-faq", "epa-battery-tip-sheet", "epa-liion-storage"),
    },
    {
        "id": "battery",
        "pattern": r"\bbatter(?:y|ies)\b|\blead[-\s]?acid\b|\bcar\s+battery\b",
        "exclude": ("lithium-battery",),
        "label": "Battery or battery pack: chemical and fire hazard",
        "why": "Batteries can leak acid or corrosive paste, short out and spark, or make explosive gas while charging.",
        "recognize": "Look for a cracked case, white or green crust, wet residue, a strong rotten-egg or acid smell, heat, bulging or loose terminals.",
        "handling": "Do not short the terminals or puncture the case. Keep sparks and flames away. Wear gloves and eye protection if the case is wet or crusty, and wash your hands afterward.",
        "cleaning": "Do not wash a leaking battery. Wipe an intact case with a damp cloth only if it is dry and sealed; if acid leaked, do not touch it and get advice from a hazardous waste site.",
        "testing": "Do not load-test a cracked, leaking or hot battery. Test only an intact battery in the device or charger it was made for.",
        "storage": "Store upright, dry and cool, with terminals protected from metal. Keep out of reach of children and pets.",
        "ppe": "Gloves and eye protection when the case looks wet, crusty or damaged.",
        "do_not_use": "Do not use a battery that is cracked, leaking, hot, swollen or has damaged terminals.",
        "disposal": "Take it to a battery retailer, battery recycler or household hazardous waste site. Do not put it in household trash. Check your local rules for lead-acid batteries.",
        "recycling": "Keep batteries in their own stream, separate from other recyclables; protect the terminals from metal contact.",
        "sources": ("epa-hhw", "epa-battery-tip-sheet"),
    },
    {
        "id": "capacitor",
        "pattern": r"\bcapacitor\b|\bmicrowave\b|\binverter\b|\bups\b|\bpower\s+supply\b|\bballast\b|\bamplifier\b|\bflash\s+unit\b|\bstarter\b",
        "label": "Capacitor or mains appliance: stored electric charge",
        "why": "Large capacitors can hold a dangerous charge after the power is off. Mains appliances and power supplies can shock or burn.",
        "recognize": "Look for a large can or cylinder on a circuit board, a mains plug or cord, a high-voltage warning label, a microwave, a power supply or an amplifier. Heat marks, a burnt smell or a buzzing sound are warning signs.",
        "handling": "Do not open the case or touch the inside. Only a qualified person should discharge or remove capacitors and power supplies. Unplug the item and do not carry it by the cord.",
        "cleaning": "Wipe only the outside with a dry cloth while it is unplugged. Do not spray or pour liquid into vents or openings.",
        "testing": "Do not test by touching or poking inside. Plug it in only if the cord, plug and case are undamaged; unplug at once if it sparks, buzzes or smells hot.",
        "storage": "Store dry, unplugged, out of reach of children, and away from water and damp floors.",
        "ppe": "Insulated gloves and eye protection if the item is damaged; never rely on gloves instead of keeping the case closed.",
        "do_not_use": "Do not use an appliance with a cracked case, damaged cord, burning smell or buzzing sound, and never open a capacitor or microwave case.",
        "disposal": "Take the whole item to an electronics recycler or household hazardous waste site. Do not put it in household trash. Check your local rules.",
        "recycling": "Keep the unit whole. Do not remove capacitors or power supplies yourself.",
        "sources": ("osha-1910-147", "osha-1910-333"),
    },
    {
        "id": "refrigerant",
        "pattern": r"\brefrigerant\b|\bfreon\b|\bair\s+condition(?:er|ing)\b|\ba/?c\s+unit\b|\brefrigerator\b|\bfridge\b|\bfreezer\b|\bheat\s+pump\b|\bdehumidifier\b|\bsealed\s+system\b",
        "exclude": ("capacitor",),
        "label": "Refrigerant system: pressure and greenhouse gas",
        "why": "Refrigerant systems are sealed and often under pressure. Refrigerant can cause frostbite and displace air, and many refrigerants are strong greenhouse gases. Releasing refrigerant is regulated.",
        "recognize": "Look for coils, a compressor, sealed copper or steel tubing marked with a refrigerant name such as R-134a, R-410A or R-22, or a fridge, freezer, air conditioner, heat pump or dehumidifier.",
        "handling": "Do not cut, bend, puncture or open the tubing or valve. Do not add or release refrigerant. Keep the unit upright and call a certified refrigeration or HVAC technician.",
        "cleaning": "Clean only the outside coils and casing with a dry cloth or soft brush while the unit is unplugged. Do not spray water into electrical parts.",
        "testing": "Do not test for leaks by opening the system or using a flame. A qualified technician tests with proper tools.",
        "storage": "Store upright, dry and out of the weather. Do not lay a fridge or freezer on its side for transport if you plan to reuse it.",
        "ppe": "Gloves and eye protection if you must move a damaged unit; keep away if you hear hissing or see frost or oily residue on tubing.",
        "do_not_use": "Do not use a unit with damaged tubing, a hissing sound, oily residue, frost on the coils, or a burning smell, and do not open the sealed system.",
        "disposal": "A certified technician must recover the refrigerant before scrapping. Take the whole unit to an appliance recycler or scrap yard that accepts sealed systems. Check your local rules.",
        "recycling": "Keep the appliance or system whole; do not cut or puncture the refrigerant circuit.",
        "sources": ("epa-608-certification", "epa-608-recovery"),
    },
    {
        "id": "crt",
        "pattern": r"\bcrt\b|\bcathode\s+ray\b|\btv\s+tube\b|\btelevision\b|\bold\s+monitor\b",
        "label": "CRT tube or old monitor: implosion, shock and lead risk",
        "why": "The glass tube is under vacuum and can implode and cut; it also holds a charge. CRT glass generally contains lead and is regulated as hazardous waste when disposed.",
        "recognize": "Look for a deep, heavy picture tube in an old television or computer monitor, a thick glass screen, or a label saying CRT.",
        "handling": "Do not bump, cut or remove the tube. Keep the case closed. Carry the unit with two people and do not press on the screen.",
        "cleaning": "Wipe the outside case and screen with a dry cloth while it is unplugged. Do not open the case or vacuum inside it.",
        "testing": "Do not test by opening the case. Plug it in only if the cord and case are undamaged; unplug at once if it sparks or smells hot.",
        "storage": "Store upright, dry and out of reach of children. Do not stack heavy items on the screen.",
        "ppe": "Gloves and eye protection if the glass is cracked; stay away from a broken tube.",
        "do_not_use": "Do not use a television or monitor with a cracked screen, damaged case or damaged cord, and never open the case.",
        "disposal": "Take the whole unit to an electronics recycler or household hazardous waste site. Many places handle CRT glass as hazardous waste. Check your local rules.",
        "recycling": "Keep the glass tube in its case; do not break or remove it.",
        "sources": ("epa-crt-stewardship", "epa-ewaste-demolition"),
    },
    {
        "id": "ewaste",
        "pattern": r"\be-?waste\b|\belectronics?\b|\bcircuit\s+board\b|\bmotherboard\b|\blaptop\b|\bcomputer\b|\btablet\b|\bcell\s+phone\b|\bsmartphone\b|\bcharger\b|\bpower\s+adapter\b|\bprinter\b|\brouter\b|\bcable\s+box\b|\bgame\s+console\b",
        "label": "Electronic waste: lead, flame retardants and stored charge",
        "why": "Electronics can contain lead solder, flame retardants, heavy metals and charged capacitors. Some also hold a lithium or button battery that can catch fire if crushed.",
        "recognize": "Any circuit board, corded or battery device, phone, laptop, charger, printer, router or other electronic item. Check for a battery door or a battery warning label.",
        "handling": "Keep the item whole. Do not smash, burn or cut it. Remove a battery only when the maker designed it to come out without tools; otherwise leave it in place.",
        "cleaning": "Wipe dust off the outside with a dry cloth. Do not wash circuit boards or use a wet vacuum inside electronics.",
        "testing": "Test a device only with its normal charger and an undamaged cord. Stop at once if it sparks, overheats, smokes or smells burnt.",
        "storage": "Store dry and out of reach of children. Keep devices with batteries from being crushed or piled in a bin.",
        "ppe": "Gloves and eye protection if the item is broken open or has sharp edges.",
        "do_not_use": "Do not use a device with a cracked case, damaged battery, damaged cord, heat marks or a burning smell.",
        "disposal": "Take electronics to an electronics recycler, retailer take-back or household hazardous waste site, not curbside recycling. Check your local rules.",
        "recycling": "Keep electronics whole. Remove a battery only when designed for easy removal, and tape its terminals or bag it separately.",
        "sources": ("epa-ewaste-demolition", "epa-hhw"),
    },
    {
        "id": "fuel-gas",
        "pattern": r"\bpropane\b|\bbutane\b|\blpg\b|\bnatural\s+gas\b|\bgas\s+(?:tank|canister|cylinder|line|valve|bottle|can)\b|\bfuel\s+(?:tank|line|pump|can|bottle)\b|\bgasoline\b|\bpetrol\b|\bkerosene\b|\bdiesel\b|\bbong\s+barrel\b",
        "label": "Fuel or gas container or line: fire and explosion risk",
        "why": "Leftover fuel or gas can ignite or explode, even in a container that looks empty. Fuel vapor can travel and find an ignition source.",
        "recognize": "Look for a fuel or gas label, a valve or hose, a pour spout, a hiss, a fuel smell, rust or dents, or a container that may have held fuel or gas.",
        "handling": "Do not open, cut, heat or puncture it. Keep it away from flames, sparks, smoking and hot surfaces. If you smell gas, leave the area and call for help. A tank or line needs a qualified fuel or gas technician.",
        "cleaning": "Do not wash out a fuel or gas container and do not pour residue down a drain. Wipe only the outside with a cloth, and wash your hands afterward.",
        "testing": "Do not test with a flame or by lighting the container. Do not open the valve to see if anything is left.",
        "storage": "Keep it upright, closed and in a cool, ventilated place away from flames, sparks and living space. Never store propane or gasoline indoors or in a basement.",
        "ppe": "Gloves and eye protection if there is residue on the outside. Keep a fire extinguisher nearby only if you can use it safely.",
        "do_not_use": "Do not use or refill a dented, rusted, leaking or unlabeled fuel or gas container, and never use a gas cylinder or line with damaged parts.",
        "disposal": "Take leftover fuel or gas containers to a household hazardous waste site. Return a gas cylinder to a gas supplier or a hazardous waste site that accepts cylinders. Check your local rules.",
        "recycling": "Keep the container closed, upright and away from flames. Do not empty it, puncture it or mix fuels.",
        "sources": ("epa-hhw", "cdc-co"),
    },
    {
        "id": "compressed-gas",
        "pattern": r"\bcompressed\s+(?:gas|air)\b|\bair\s+(?:tank|cylinder)\b|\bco2\b|\boxygen\s+(?:tank|cylinder)\b|\bnitrous\b|\bcylinder\b",
        "label": "Compressed gas cylinder: sudden release and projectile risk",
        "why": "A dented, heated or damaged cylinder can release gas hard enough to injure someone or become a projectile.",
        "recognize": "Look for a thick metal cylinder, a valve and cap, a pressure label or a gas name stamp. Dents, rust, heat marks, a hiss or a damaged valve are warning signs.",
        "handling": "Do not drop, dent, heat or remove the valve. Never roll, slide or drag a cylinder, and do not lift it by the valve. Keep the protective cap on when it is not in use. Let a gas supplier handle it.",
        "cleaning": "Wipe dust off the outside with a dry cloth. Do not wash or submerge the valve area.",
        "testing": "Do not test for leaks with a flame or by cracking the valve. A gas supplier or qualified person should check it.",
        "storage": "Store upright and secured so it cannot fall, in a well-ventilated place away from heat, exits and living space. Keep the valve cap on.",
        "ppe": "Gloves and eye protection. Stay away if you hear a hiss or smell gas.",
        "do_not_use": "Do not use a dented, rusted, leaking, unlabeled or damaged cylinder, and never use one with a damaged valve.",
        "disposal": "Return the cylinder to a gas supplier or take it to a hazardous waste site that accepts cylinders. Do not put it in household trash. Check your local rules.",
        "recycling": "Keep the valve closed and the cylinder upright. Do not drop, dent, heat or remove the valve.",
        "sources": ("osha-compressed-gas",),
    },
    {
        "id": "asbestos",
        "pattern": r"\basbestos\b|\binsulation\b|\bpopcorn\s+ceiling\b|\bpipe\s+wrap\b|\bfloor\s+tile\b|\bfloor\s+vinyl\b|\broofing\b|\bsiding\b",
        "label": "Old insulation or building material: possible asbestos",
        "why": "Old insulation, pipe wrap, floor tile, roofing and siding can contain asbestos fibers that harm the lungs when breathed in.",
        "recognize": "You generally cannot tell by looking. Treat fuzzy pipe wrap, loose or crumbling insulation, old popcorn ceiling, old floor tile and cement siding or roofing as suspect unless it is labeled or has been tested.",
        "handling": "Do not break, sand, cut, sweep or vacuum it dry. Keep it damp and sealed. Assume old material can contain asbestos until it is tested. Do not touch damaged material.",
        "cleaning": "Do not dry sweep or use a normal vacuum. Wipe small intact surfaces with a damp cloth and throw the cloth away in a sealed bag; for any damage, call a trained professional.",
        "testing": "Do not test it yourself and do not disturb it to take a sample. A trained and accredited asbestos professional takes samples.",
        "storage": "Leave it in place, sealed or enclosed, and keep people and pets away from damaged material.",
        "ppe": "If you must move away from damaged material, cover your mouth and nose, wear gloves and eye protection, and wash afterward. This is not protection for doing removal work.",
        "do_not_use": "Do not reuse or salvage old insulation, pipe wrap, floor tile, roofing or siding that may contain asbestos. Do not disturb damaged material.",
        "disposal": "Use a trained asbestos professional for removal. Ask your local waste authority where sealed asbestos material is accepted and what rules apply.",
        "recycling": "Leave suspected asbestos material whole and sealed. Do not break, cut, sand, sweep or vacuum it dry.",
        "sources": ("epa-asbestos",),
    },
    {
        "id": "lead-paint",
        "pattern": r"\blead\s+paint\b|\blead\b|\bold\s+paint\b|\bwindow\s+sash\b|\bdoor\s+trim\b",
        "label": "Old paint or coated surface: possible lead",
        "why": "Old paint on windows, doors, trim and siding can contain lead, which harms the brain and nerves. Sanding or burning it makes dangerous dust and fumes.",
        "recognize": "Chalking, peeling or chipping paint in a home or on old furniture or salvage, especially if the building was built before 1978. A home test kit can help but does not replace a professional inspection.",
        "handling": "Do not sand, scrape, burn or dry-sweep it. Wash your hands after touching it and keep children away. Keep painted surfaces intact or covered.",
        "cleaning": "Clean dust with a damp cloth or wet wipe. Do not dry sweep or use a household vacuum on paint dust. Wash hands and face before eating or drinking.",
        "testing": "Do not test by sanding or burning. Use a home lead test kit only as a rough check and have a professional inspect if you plan to disturb paint in pre-1978 housing.",
        "storage": "Keep painted pieces and debris contained, sealed and out of reach of children and pets.",
        "ppe": "Gloves and a respirator if you must move painted debris; wear protective clothing and wash it separately.",
        "do_not_use": "Do not reuse old painted salvage for food or drinking-water contact, and do not sand or burn it. Do not reuse chipping paint or painted trim in a child's room.",
        "disposal": "Check with your local waste authority before disposal. Work that disturbs paint in pre-1978 housing needs lead-safe work practices or an EPA-certified renovation firm. Check your local rules.",
        "recycling": "Keep painted debris contained and sealed. Do not sand, scrape or burn it.",
        "sources": ("epa-lead-rrp-contractors", "epa-lead-rrp-work"),
    },
    {
        "id": "mercury",
        "pattern": r"\bmercury\b|\bthermometer\b|\bfluorescent\b|\bcompact\s+fluorescent\b|\bold\s+thermostat\b",
        "label": "Mercury: toxic liquid metal",
        "why": "Mercury from thermometers, switches, thermostats and some bulbs is toxic and gives off vapor. It can harm the brain, kidneys and unborn children.",
        "recognize": "Look for old glass thermometers, round or old thermostats, silent mercury switches, fluorescent tubes and CFL bulbs, and silvery beads or residue if one breaks.",
        "handling": "Do not break it or touch the beads. If it breaks, do not vacuum it or sweep it with a broom; ventilate the room, keep children and pets away, and follow local mercury spill advice.",
        "cleaning": "Never vacuum or use a broom on mercury. Use disposable gloves and wipe beads together with a damp paper towel, seal all waste in a bag and call your waste authority for disposal advice.",
        "testing": "Do not take the item apart to see the mercury. Keep old thermostats, switches and bulbs whole.",
        "storage": "Store whole and upright in a closed, leak-proof container out of reach of children, away from heat.",
        "ppe": "Gloves and eye protection if the item is broken. Do not handle mercury with bare skin.",
        "do_not_use": "Do not use or keep a broken mercury item, and do not use old mercury thermometers or thermostats for food, water or heating controls.",
        "disposal": "Take intact mercury-containing items and bulbs to a household hazardous waste site or mercury recycler. Do not put them in regular trash; some areas prohibit it. Check your local rules.",
        "recycling": "Keep the item whole. Do not break it or remove the mercury.",
        "sources": ("epa-mercury-products", "epa-mercury-bulbs"),
    },
    {
        "id": "smoke-detector",
        "pattern": r"\bsmoke\s+(?:detector|alarm)\b|\bionization\b|\bamericium\b",
        "label": "Smoke detector: some contain a radioactive source",
        "why": "Some ionization smoke detectors use a very small americium-241 source. It is safe inside the sealed chamber, but tampering with it can damage the shielding.",
        "recognize": "Look for a round ceiling smoke alarm, the letters 'ionization' or 'Am-241' on the back label, or a radiation symbol on the back.",
        "handling": "Do not take it apart or burn it. Do not damage the chamber or the foil inside. Keep the detector whole.",
        "cleaning": "Wipe the outside cover with a dry or slightly damp cloth. Do not open the chamber or wash it.",
        "testing": "Use only the test button as the maker directs. Do not test by opening the unit or poking the chamber.",
        "storage": "Store whole and dry. Keep it away from children and pets.",
        "ppe": "None for an intact detector. Gloves if the case is dirty or cracked; keep away if it is broken open.",
        "do_not_use": "Do not use an old smoke detector as a salvaged alarm, and do not take it apart or reuse its chamber or source.",
        "disposal": "Follow your local rules. Some communities collect smoke detectors for recycling, and household disposal may be allowed; ask your local waste authority. Do not burn it.",
        "recycling": "Keep the detector whole and do not tamper with it; check local rules for recycling or household disposal.",
        "sources": ("nrc-smoke-detectors", "epa-americium-smoke"),
    },
    {
        "id": "sharps",
        "pattern": r"\bsharps?\b|\bbroken\s+glass\b|\bglass\s+shards?\b|\bneedles?\b|\bsyringe\b|\brazor\b|\bblade\b",
        "label": "Sharps or broken glass: cut risk",
        "why": "Broken glass, blades and needles can cut you and may carry contamination.",
        "recognize": "Look for cracked glass, sharp metal edges, blades, needles or any item with exposed sharp points.",
        "handling": "Wear cut-resistant gloves and eye protection. Pick up pieces with tongs or a dustpan, not bare hands. Put sharp pieces in a rigid, labeled container with a lid.",
        "cleaning": "Wipe the area with a damp paper towel, then wash your hands. Do not press on broken glass or blades with a bare hand.",
        "testing": "Do not test sharp or broken items by hand. If a glass or ceramic item is cracked, stop using it.",
        "storage": "Keep the rigid container closed, upright and out of reach of children and pets until disposal.",
        "ppe": "Cut-resistant gloves and eye protection. Use tongs or a dustpan to pick up pieces.",
        "do_not_use": "Do not reuse chipped or cracked glass, dull or bent blades, or any needle or syringe. Do not use a container with cracked glass for food or water.",
        "disposal": "Check your local rules for sharps and broken glass disposal. Keep sharps in a rigid, labeled container and out of loose trash.",
        "recycling": "Put sharp pieces in a rigid, labeled container with a lid; keep them out of loose trash and single-stream recycling.",
        "sources": ("cdc-flood-ppe", "cdc-mold-tips"),
    },
    {
        "id": "mold-contamination",
        "pattern": r"\bmold\b|\bmould\b|\bsewage\b|\bblack\s+water\b|\bgrey\s+water\b|\bflood\s+water\b|\bcontaminated\b",
        "label": "Mold or contaminated material: breathing and skin risk",
        "why": "Mold, sewage and flood water can make people sick when breathed, swallowed or touched. Some people with asthma or weak immune systems are at higher risk.",
        "recognize": "Look for musty smells, black, green or white spots, damp or warped material, water stains, sludge or a sewage smell. Hidden mold can be under cushions, carpet or wall material.",
        "handling": "Do not breathe dust or touch it with bare skin. Wear gloves, eye protection and at least a NIOSH-approved N-95 respirator. Keep children and people with breathing problems away. A large area needs a professional.",
        "cleaning": "Clean hard surfaces with detergent and water while wearing protective gear. Do not mix cleaners, including bleach and ammonia. Wash hands, face and clothing after cleanup.",
        "testing": "Do not dry-sweep or sniff to test. If material stayed wet with flood water and cannot be cleaned and dried completely, treat it as contaminated and discard it.",
        "storage": "Keep wet or moldy material bagged and outside living space until disposal. Dry clean items completely before storing.",
        "ppe": "Gloves, eye protection, NIOSH-approved N-95 respirator or better, waterproof boots and long sleeves. Wash clothing separately.",
        "do_not_use": "Do not reuse soft items such as cushions, mattresses, fabric or particle board that stayed wet with flood water or mold and cannot be fully cleaned and dried.",
        "disposal": "Bag contaminated material and take items that cannot be cleaned and dried outside for disposal. Check local rules for moldy debris and household hazardous waste.",
        "recycling": "Bag contaminated material before it leaves the area. Do not dry-sweep or shake it; check local rules for moldy debris.",
        "sources": ("cdc-mold-tips", "cdc-mold-guide", "cdc-flood-ppe"),
    },
    {
        "id": "mains-voltage",
        "pattern": r"\bmains\b|\bhigh[-\s]?voltage\b|\b120\s?v\b|\b230\s?v\b|\b240\s?v\b|\bbreaker\s+panel\b|\bservice\s+panel\b|\bhouse\s+wiring\b|\bdistribution\s+board\b",
        "label": "Mains-voltage part: electric shock risk",
        "why": "Mains voltage can kill. Parts can stay live after the switch is off, and stored charge can remain in capacitors.",
        "recognize": "Look for a household plug or cord, a breaker or service panel, house wiring, a 120 V or 240 V label, or a warning sticker. Frayed, cut, melted or hot cords are warning signs.",
        "handling": "Treat it as live. Unplug it or switch off at the breaker and test for power before touching it. Do not open a service panel. Only a qualified electrician should work on house wiring.",
        "cleaning": "Wipe the outside with a dry cloth only while it is unplugged. Keep water away from outlets, panels and cords.",
        "testing": "Do not test with bare hands or a wet finger. Use a proper tester only if you are trained; otherwise call an electrician. Stop if you see sparks or smell burning.",
        "storage": "Store unplugged, dry and out of reach of children. Do not pile items on cords or cover vents.",
        "ppe": "Insulated gloves and eye protection if the item is damaged; never rely on gloves instead of keeping the case closed and the power off.",
        "do_not_use": "Do not use an item with a damaged cord, plug, outlet or panel, and do not reuse house wiring or breaker parts. Do not tape a damaged cord and keep using it.",
        "disposal": "Take electrical appliances and wiring to an electronics recycler or household hazardous waste site. Do not put them in household trash. Check your local rules.",
        "recycling": "Do not disassemble the item. Keep cords and plugs attached and untangled; take it to an electronics recycler or household hazardous waste site.",
        "sources": ("osha-1910-333", "osha-1910-147"),
    },
    {
        "id": "unknown-chemical",
        "pattern": r"\bunlabeled\b|\bunknown\s+(?:liquid|chemical|substance|jug|bottle|can|powder)\b|\bchemical\b|\bjug\b|\bcanister\b|\bsolvent\b|\bpaint\s+thinner\b|\bpesticide\b|\bantifreeze\b|\bacid\b|\bdrain\s+cleaner\b",
        "label": "Unknown or unlabeled liquid or chemical",
        "why": "An unlabeled or unknown substance can be toxic, burn skin, give off fumes or react with other products.",
        "recognize": "Look for a jug or bottle with no label, a faded or torn label, a homemade label, a strong smell, crystals around the cap, or a container that may have held a chemical or fuel.",
        "handling": "Do not open, sniff, taste or mix it. Keep it sealed, upright and away from children and pets. If it leaks, move away and call local hazmat or your waste authority.",
        "cleaning": "Do not wash it down a drain. Wipe the outside of a sealed container with a damp cloth and wash your hands; if it leaks, call your local hazmat or waste authority.",
        "testing": "Do not test by sniffing, tasting, lighting or mixing. Treat it as hazardous until a qualified person identifies it.",
        "storage": "Keep it sealed, upright and in a cool, ventilated place away from food, water, heat and other chemicals. Never store it in a food or drink container.",
        "ppe": "Gloves and eye protection if the outside is wet or stained. Do not open the container.",
        "do_not_use": "Do not use the substance for anything, do not reuse the container for food or water, and do not mix it with anything.",
        "disposal": "Take it to a household hazardous waste site. If it leaks, call local hazmat or your waste authority. Do not pour it down a drain or put it in household trash. Check your local rules.",
        "recycling": "Keep the container sealed and upright. Do not open it, sniff it, empty it or mix it with anything.",
        "sources": ("epa-hhw",),
    },
)


def rule_sources(rule: Dict[str, object]) -> list:
    """Return verified source records for one rule."""
    return source_records(tuple(rule.get("sources") or ()))


def validate_rules() -> list:
    """Return a list of plain problems with the rule table (empty when valid)."""
    problems = []
    seen = set()
    for index, rule in enumerate(HAZARD_RULES):
        ident = str(rule.get("id") or f"rule-{index}")
        if ident in seen:
            problems.append(f"duplicate hazard id: {ident}")
        seen.add(ident)
        for key in REQUIRED_FLAG_KEYS:
            if key in ("id", "level", "sources"):
                continue
            if not str(rule.get(key) or "").strip():
                problems.append(f"{ident}: missing {key}")
        source_ids = tuple(rule.get("sources") or ())
        if not source_ids:
            problems.append(f"{ident}: missing sources")
        for source_id in source_ids:
            if source_id not in SOURCES:
                problems.append(f"{ident}: unknown source {source_id}")
    return problems
