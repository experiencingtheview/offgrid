"""Study guide source data for mechanical, electrical, energy, agriculture and food topics."""

from __future__ import annotations

from typing import Any, Dict

GUIDES: Dict[str, Any] = {}

GUIDES["mechanical-tool-safety"] = (
    [
        "Hand tools are safe when the tool fits the job and the work is held still. Wear eye protection, inspect the handle and head, and choose the right size for the nut, screw or material. A tool that slips or cracks is a stop sign.",
        "Secure the workpiece so it cannot move, keep your hands behind cutting edges and use steady force away from your body. Even hand tools throw chips, and springs or hammers can hurt without warning. Retire damaged tools instead of working around them.",
    ],
    [
        ("personal protective equipment (PPE)", "Gear worn to lower a risk, such as eye protection and gloves."),
        ("workpiece", "The item you are cutting, holding or fastening."),
        ("mushroomed head", "A chisel or punch head that has spread and cracked from hammer blows and can throw metal chips."),
    ],
    [
        ("What do you do when a wrench slips and shows a metal burr on the handle?", "Stop and replace or repair the damaged tool before using it again."),
        ("Which tool fits a hex bolt correctly?", "The wrench or socket that fits the bolt flats snugly."),
        ("Why is eye protection needed for hand cutting and hammering?", "Hand tools can throw chips and broken pieces into your eyes."),
        ("Where do your hands belong when you cut with a hand tool?", "Behind the cutting edge and away from the path of the blade."),
    ],
    (
        "A wrench slips on a bolt and you see a burr on the handle. You still have one more bolt to turn. What do you do?",
        "Stop, remove the damaged wrench from use and replace or repair it. Finish the job only with a sound tool of the correct size.",
        "A slipping tool can cut your hand or round the bolt. A cracked or burred tool is not safe for even one more turn.",
    ),
    [
        "Using a tool that is the wrong size and forcing it to fit.",
        "Leaving the workpiece loose while cutting or drilling.",
        "Skipping eye protection because a tool is hand-powered.",
    ],
    [
        "Inspect each tool for cracks, burrs and loose handles.",
        "Put on eye protection before cutting or hammering.",
        "Secure the workpiece.",
        "Use the correct tool size and steady force away from your body.",
        "Retire any tool that slips or cracks; get qualified repair for power tools.",
    ],
)

GUIDES["mechanical-bicycle"] = (
    [
        "A quick walk-around before a ride finds problems while you are still standing still. Squeeze both brakes, check the tyres, chain, bolts and lights, and shake the handlebars and wheels to feel for looseness.",
        "Test slowly in a safe place before you ride in traffic. A bicycle with a failed brake, a cracked frame or a loose wheel must not be ridden. Push it home or have a qualified bike shop check the parts you cannot inspect safely.",
    ],
    [
        ("brake pads", "The rubber or disc pads that press on the wheel to slow and stop the bicycle."),
        ("headset", "The bearings in the front of the frame that let the fork and handlebars turn smoothly."),
        ("walk-around", "A full visual and hand check of a bicycle before a ride."),
    ],
    [
        ("Which pre-ride check matters most for stopping safely?", "Both brakes must stop the wheel firmly when you squeeze the levers."),
        ("In what order should you check a bicycle before a ride?", "Squeeze the brakes and check the tyres, check the chain, bolts and lights, then ride slowly in a safe area to test."),
        ("Can you ride normally with one working brake and one broken brake?", "No. Stop and fix the brake or walk the bicycle."),
        ("What do you do if the front wheel feels loose when you shake the handlebars?", "Stop and have the headset and wheel checked before riding."),
    ],
    (
        "You pull a bicycle out of a shed and the front wheel wiggles when you shake the handlebars. Your friend says it is fine for a short ride. What do you do?",
        "Do not ride it. Walk the bicycle or have a bike shop check the wheel and headset first.",
        "A loose wheel or steering part can fail and throw you into traffic. The fix is quick for a shop and not worth the risk.",
    ),
    [
        "Riding with one failed brake because the other one works.",
        "Ignoring a soft tyre, bent rim or slipping chain before a ride.",
        "Testing a repaired bike in busy traffic instead of a safe place.",
    ],
    [
        "Squeeze both brakes and check the tyres.",
        "Check the chain, bolts, lights and frame for damage.",
        "Shake the handlebars and wheels to feel for looseness.",
        "Ride slowly in a safe place before any road ride.",
        "Stop and walk the bike if brakes, frame, steering or wheels fail.",
    ],
)

GUIDES["energy-battery-basics"] = (
    [
        "Battery projects start with matching voltage and chemistry. Use the charger, fuse and connectors the maker specifies, keep cells dry and cool, and connect one circuit at a time. A fuse protects the wiring by melting or tripping when current is too high.",
        "Damaged cells are dangerous. Stop charging right away if a battery becomes hot, puffy, wet or damaged. Move it away from fuel, monitor it from a safe distance and get advice from a qualified technician or battery recycler.",
    ],
    [
        ("lithium-ion battery", "A rechargeable battery that can overheat or catch fire if shorted, overcharged or damaged."),
        ("fuse", "A safety part that melts or trips to cut the circuit when current is too high."),
        ("chemistry", "The type of battery, such as lithium-ion or nickel-metal hydride, which needs its own charger."),
        ("short circuit", "A direct low-resistance path between terminals that lets too much current flow."),
    ],
    [
        ("Which rule is correct for a lithium battery pack?", "Use the specified charger and fuse, and stop if the cell gets hot or swollen."),
        ("Is a swollen lithium battery safe to use if it still charges?", "No. Stop using it and keep it away from fuel for safe collection."),
        ("What is a fuse for in a battery circuit?", "It cuts the circuit when current gets too high and so protects the wiring."),
        ("What do you do when a battery pack becomes hot and puffy during charging?", "Stop charging, unplug it if safe, move it away from fuel and monitor it from a safe distance."),
    ],
    (
        "A battery pack is warm and slightly puffy while on the charger. What is the safe response?",
        "Stop charging, unplug the charger if safe, move the pack away from fuel on a non-flammable surface and get advice for collection.",
        "Heat and swelling are warning signs of a damaged cell. Do not keep charging or press the pack.",
    ),
    [
        "Charging a swollen or damaged battery to see if it recovers.",
        "Connecting mismatched batteries or chargers in parallel.",
        "Laying tools across bare battery terminals.",
    ],
    [
        "Identify the battery chemistry and voltage first.",
        "Use only the specified charger and fuse.",
        "Charge on a cool, dry, non-flammable surface and watch for heat.",
        "Keep cells dry and never short the terminals.",
        "Stop for heat, swelling, leaks or damage and get qualified advice.",
    ],
)

GUIDES["mechanical-fasteners"] = (
    [
        "A fastener holds parts together safely only when thread, size and material match. Turn the bolt into the nut by hand for several turns. If it binds or wobbles, the thread or size is wrong. Forcing it makes a cross-thread that will not hold.",
        "Tighten a matched bolt snugly with the right wrench. A longer wrench does not make a small bolt safer to over-tighten. Stop for stripped threads, cracked parts or safety-critical joins such as brakes or seat posts and get the correct part or qualified help.",
    ],
    [
        ("thread", "The spiral ridge on a bolt or inside a nut that lets it screw in and hold."),
        ("cross-thread", "Damage caused by turning a bolt into a thread at the wrong angle or size."),
        ("thread pitch", "The distance between two thread ridges. A bolt and nut must match it."),
        ("stripped thread", "A thread worn or torn away so the fastener can no longer grip."),
    ],
    [
        ("How do you check that a bolt matches a nut?", "Turn the bolt in by hand for several turns. It should move smoothly before you use a tool."),
        ("Does a longer wrench make a small bolt safer to tighten as hard as possible?", "No. Over-tightening can strip the thread or crack the part."),
        ("What is the safe order for joining two parts with a bolt?", "Find the matching thread and size, start the bolt by hand, then tighten snug with the right wrench."),
        ("What is it called when a bolt is forced into a thread at the wrong angle?", "Cross-threading."),
    ],
    (
        "A drawer handle bolt will not turn by hand after the first turn, but a wrench would force it. What do you do?",
        "Stop, remove the bolt and check the size and thread against the hole. Use a matching bolt or repair the thread instead of forcing it.",
        "A bolt that binds by hand is the wrong size or angle. Forcing it strips the thread and makes the join weaker.",
    ),
    [
        "Using a wrench to force a bolt that will not start by hand.",
        "Mixing bolts and nuts with different thread pitch.",
        "Over-tightening small fasteners with a long wrench.",
    ],
    [
        "Match thread pitch, diameter and material first.",
        "Start every bolt by hand for several turns.",
        "Tighten snugly with the correct size wrench.",
        "Stop and replace any stripped or cracked fastener.",
        "Get qualified help for safety-critical joins.",
    ],
)

GUIDES["mechanical-troubleshooting"] = (
    [
        "Start with the symptom, not with parts. Write exactly what you hear, see or feel and when it happens. Secure the item, wear eye protection and check one likely cause at a time with safe tools. A slow turn of a wheel or pedal often shows where a noise comes from.",
        "Test gently and stop when anything feels unsafe. Brakes, cracked frames, steering and sealed systems such as pressure, fuel or springs need a qualified mechanic. Replace a stripped fastener with the correct size; do not force a damaged hole.",
    ],
    [
        ("symptom", "The change you notice, such as a noise, wobble, leak or drag, and when it happens."),
        ("diagnosis", "Finding the cause of a fault by checking one likely reason at a time."),
        ("stop list", "Written faults that are beyond basic checks and need a qualified mechanic."),
    ],
    [
        ("What is the first step when a bicycle starts making a rubbing noise?", "Stop, secure the bicycle and find where the sound comes from by turning the wheel or pedals slowly."),
        ("Is it safe to keep riding a bicycle with a cracked frame or loose wheel if it still rolls?", "No. Stop and have a qualified mechanic check it."),
        ("In what order do you diagnose a simple mechanical fault?", "Describe the symptom and when it happens, check one likely cause at a time with eye protection, then test gently and stop if anything feels unsafe."),
        ("What do you do when a bolt turns freely and looks stripped?", "Stop, remove the damaged fastener and replace it with the correct size. Use a mechanic if the hole is damaged."),
    ],
    (
        "A drawer runner makes a grinding sound only when it is pulled out. What is the safest way to find the cause?",
        "Write the symptom, secure the drawer, check one likely cause at a time and look for a loose or worn part. Stop for cracks or sharp damage.",
        "One check at a time shows which cause is real. Forcing a stuck or damaged part can cut you or break the drawer.",
    ),
    [
        "Taking parts apart before writing the exact symptom.",
        "Forcing a stuck part or riding a bicycle with a cracked frame.",
        "Opening sealed pressure, fuel or spring-loaded systems.",
    ],
    [
        "Write the symptom and when it happens.",
        "Secure the item and wear eye protection.",
        "Check one likely cause at a time.",
        "Test gently and stop for anything unsafe.",
        "Use a qualified mechanic for brakes, frames, steering or sealed systems.",
    ],
)

GUIDES["electrical-safety"] = (
    [
        "Mains electricity can shock, burn or kill, and damaged wiring can start a fire. Treat fixed wiring, breaker panels and wall sockets as a hard boundary for beginners. Practice only with unplugged, low-voltage battery projects.",
        "Keep water away from electrical equipment, replace damaged cords instead of taping them, and keep others away from a sparking outlet or burning smell. Call a qualified electrician for fixed wiring; switch off power at the breaker only if it is safe to reach.",
    ],
    [
        ("mains wiring", "The fixed electrical wiring in a building that carries high voltage from the supply."),
        ("GFCI", "A safety device that cuts power quickly when current leaks to ground or through a person."),
        ("lockout", "A rule or device that keeps power off while work is being done, controlled by a qualified person."),
        ("low-voltage", "A small-voltage battery circuit, such as a 9-volt or LED project, safe for beginner practice."),
    ],
    [
        ("What is the safest action when a wall socket sparks and the lamp flickers?", "Do not touch it, keep people away and call a qualified electrician."),
        ("Which electrical item is safe for a beginner to handle after unplugging?", "A low-voltage battery-powered LED project."),
        ("Does switching off a wall switch prove that a fixed circuit is safe to touch?", "No. The circuit may still be live. Only a qualified electrician should work on fixed wiring."),
        ("In what order do you respond to an electrical hazard?", "Stop and keep the area dry, keep people away from the hazard, then call a qualified electrician for fixed wiring."),
    ],
    (
        "A wall outlet is warm and has a burning smell. A friend wants to open it and check the wires. What do you say?",
        "No. Do not touch it or open the outlet. Keep people away and call a qualified electrician.",
        "A warm outlet or burning smell can mean a loose or overloaded connection that may start a fire. Fixed wiring belongs to a qualified electrician.",
    ),
    [
        "Opening a breaker panel or touching fixed wiring without training.",
        "Taping a damaged cord instead of replacing it.",
        "Using water or wet hands near electrical equipment.",
    ],
    [
        "Treat mains wiring as lethal and off limits.",
        "Keep water away from electrical equipment.",
        "Replace damaged cords and never tape them.",
        "Practice only unplugged low-voltage battery projects.",
        "Call a qualified electrician for fixed wiring, sparking outlets or burning smells.",
    ],
)

GUIDES["electrical-multimeter"] = (
    [
        "A multimeter measures voltage, current or resistance. Before you measure, check the dial range, the lead condition and the safety category rating for the circuit. Choose the correct voltage range and connector so the meter does not short a live part.",
        "Test the meter on a known safe source before you trust a reading. A zero reading does not always prove a circuit is dead. Beginners measure only low-voltage isolated circuits; a mains socket is a stop line and belongs to a qualified electrician.",
    ],
    [
        ("multimeter", "A meter that measures voltage, current or resistance."),
        ("CAT rating", "A safety category on a meter and leads that shows the voltage and energy level they can handle safely."),
        ("continuity", "A test that checks whether a path through a wire or fuse is unbroken."),
        ("range", "The setting on the meter that matches the voltage or current you expect to measure."),
    ],
    [
        ("What should you check on a multimeter before measuring voltage?", "The dial range, lead condition and safety category for the circuit."),
        ("In what order do you set up a multimeter measurement?", "Choose the correct voltage range and connector, check the leads for damage, then test on a known safe source before measuring."),
        ("Does a meter reading of zero always prove a circuit has no voltage?", "No. Check the meter on a known source and treat unknown circuits as live."),
        ("What do you say when a friend asks you to probe a mains socket just to see?", "No. Use a qualified electrician. Beginners measure only low-voltage isolated circuits."),
    ],
    (
        "Your multimeter reads zero on a battery circuit, but the lamp still flickers. What do you check next?",
        "Stop, check the meter on a known good battery, check the range and leads, then test the circuit points again with the battery disconnected where possible.",
        "A bad range, lead or fuse can give a false zero. A known-source check shows whether the meter can be trusted.",
    ),
    [
        "Probing mains voltage without training or rated equipment.",
        "Using cracked leads or a meter with no safety rating.",
        "Trusting a zero reading without checking a known source.",
    ],
    [
        "Check the meter's range and CAT rating first.",
        "Inspect leads for cracks or damage.",
        "Test the meter on a known safe source.",
        "Measure only low-voltage isolated circuits.",
        "Leave mains probing and damaged leads to a qualified electrician.",
    ],
)

GUIDES["electrical-low-voltage-circuits"] = (
    [
        "A low-voltage circuit runs from a battery through wires and parts back to the battery. A series circuit shares one path, while a parallel circuit gives each branch its own path. A fuse sits in series on one leg and opens the circuit if current gets too high.",
        "Check the battery voltage and the LED rating before you connect anything. Keep wires and connectors tidy, test with a multimeter and feel for heat. Practice only on a dry bench with battery power; any mains-powered or heated part is a stop line.",
    ],
    [
        ("series circuit", "A circuit with one path, so the same current flows through every part."),
        ("parallel circuit", "A circuit with separate branches, each with its own path to the battery."),
        ("polarity", "Which side of a part connects to the positive or negative terminal."),
        ("fuse", "A safety part in series that opens the circuit when current is too high."),
    ],
    [
        ("What is the job of a fuse in a low-voltage circuit?", "It opens the circuit if the current gets too high."),
        ("How does a parallel circuit differ from a series circuit?", "Each branch in a parallel circuit has its own path to the battery, while a series circuit shares one path."),
        ("In what order do you build a fused LED circuit?", "Check the battery voltage and LED rating, wire the LED with a fuse in series on one leg, then test with the multimeter and feel for heat."),
        ("What should you do if asked to test a lamp circuit that plugs into the wall?", "Do not open or test mains circuits. Choose a battery project or call a qualified electrician."),
    ],
    (
        "You want to build two LED lamps from one battery. Should you use one shared path or separate branches?",
        "Use a parallel circuit so each LED has its own path, with the correct resistor and a fuse on the battery leg, and check voltage and heat with a meter.",
        "Separate branches let each LED work on its own path. A fuse and the correct resistor protect the parts.",
    ),
    [
        "Using mains-powered parts or a soldering iron without training for a beginner circuit.",
        "Skipping the fuse or using wires that are too thin.",
        "Connecting an LED without checking its rating and polarity.",
    ],
    [
        "Practice only with battery-powered low-voltage parts.",
        "Check voltage, polarity and the LED rating first.",
        "Put a fuse in series on one leg.",
        "Test with a multimeter and check for heat.",
        "Stop for mains parts, smoke or heat and get qualified help.",
    ],
)

GUIDES["electrical-troubleshooting-low-voltage"] = (
    [
        "To trace a dead low-voltage circuit, disconnect the battery first and check your meter on a known source. Inspect for loose wires, heat marks or a burnt smell. Then check the fuse and test continuity along one path at a time.",
        "Find the cause before you replace anything. Replace a blown fuse only with the same rating, then retest. If a battery is warm, swollen or a fuse blows again, stop, disconnect the battery when safe and get qualified advice.",
    ],
    [
        ("fault tracing", "Finding the failed or damaged part in a circuit by testing one path at a time."),
        ("continuity", "A meter check that shows whether a wire or fuse path is unbroken."),
        ("rating", "The voltage and current a fuse or part is made to handle."),
    ],
    [
        ("What should you do before touching parts of a dead low-voltage battery circuit?", "Disconnect the battery and check the meter on a known source."),
        ("Does a meter reading zero always prove a circuit is safe to touch?", "No. Check the meter on a known source and disconnect the battery before touching parts."),
        ("In what order do you trace a low-voltage fault?", "Disconnect the battery and inspect for heat, damage or smell, check the fuse and test continuity, then find and fix the fault, replace the fuse with the same rating and retest."),
        ("What is the safe step when a fuse is blown and the battery pack is warm?", "Stop, disconnect the battery when safe, keep it away from fuel and get advice. Do not just swap the fuse and retry."),
    ],
    (
        "A low-voltage lamp is dead, and a new fuse blows as soon as you connect the battery. What do you do?",
        "Stop. Disconnect the battery and look for a short or a damaged wire before trying another fuse.",
        "A fuse that blows again means a real fault still exists. Replacing fuses without finding the cause can overheat wiring.",
    ),
    [
        "Touching circuit parts while the battery is still connected.",
        "Replacing a fuse with a higher rating or a wire link.",
        "Continuing when a battery is hot or swollen.",
    ],
    [
        "Disconnect the battery before touching any part.",
        "Check the meter on a known source first.",
        "Inspect for heat, damage or a burnt smell.",
        "Check the fuse and test one path for continuity.",
        "Fix the cause, use the same fuse rating and stop for hot or swollen batteries.",
    ],
)

GUIDES["energy-solar-basics"] = (
    [
        "A solar power budget starts on paper. List each device with its watts and hours used per day, multiply to get daily watt-hours, then add a margin for cloudy weather and losses in charging and wiring. Choose a panel, charger and battery that match the numbers.",
        "Solar panels make dangerous voltage in daylight, even when the sun seems weak. Cover panels before you handle or rewire them and use rated connectors. Fixed building wiring, permits and sizing you cannot confirm belong to a qualified solar installer or electrician.",
    ],
    [
        ("watt-hour", "The energy used by one watt for one hour, found by multiplying watts by hours."),
        ("power budget", "A plan that lists daily energy use and sizes the panel, charger and battery to match."),
        ("margin", "Extra capacity added for cloudy days and energy losses."),
        ("rated connector", "A connector made for the voltage and current of your solar setup."),
    ],
    [
        ("What does a solar power budget start with?", "Listing each device's watts and hours of use per day."),
        ("In what order do you plan a small solar setup?", "List devices and daily watt-hours, add a margin for cloudy weather and losses, then choose a panel, charger and battery to match."),
        ("Is a solar panel safe to handle uncovered in bright daylight?", "No. Cover the panel before handling or rewiring it because it makes voltage in daylight."),
        ("How do you calculate daily energy in watt-hours?", "Multiply each device's watts by the hours it runs, then add the results."),
    ],
    (
        "You want to charge one phone and one radio with a small panel. What is your first step?",
        "Write a budget: list the phone and radio watts and daily hours, add a cloudy-day margin, then choose a matching panel, charger and battery.",
        "A paper budget shows what size parts to buy and keeps you from guessing with connectors and fuses.",
    ),
    [
        "Buying a panel and battery before calculating daily energy use.",
        "Wiring panels while they are uncovered in daylight.",
        "Planning a connection to house wiring without an installer.",
    ],
    [
        "List each device's watts and daily hours.",
        "Add a margin for clouds and losses.",
        "Match panel, charger and battery to the numbers.",
        "Cover panels in daylight before handling them.",
        "Use rated connectors and stop for fixed wiring or uncertain sizing.",
    ],
)

GUIDES["energy-charge-controller-fusing"] = (
    [
        "In a small solar setup, the charge controller controls charging so the battery is not overcharged or drained back into the panel at night. A fuse on the battery wire opens the circuit when current is too high. Both must be rated for your panel voltage and current.",
        "Read the labels, choose rated parts and size wires to the current. Wire while the panel is covered and unpowered, connect the controller in the maker's order and check polarity with a meter. Fixed building wiring, permits and grid connections need a qualified installer.",
    ],
    [
        ("charge controller", "A device between a solar panel and battery that controls charging and stops reverse flow."),
        ("fuse", "A safety part on the battery wire that opens the circuit when current is too high."),
        ("polarity", "The correct positive and negative connection of each wire."),
        ("amp rating", "The current a fuse, wire or controller is made to carry safely."),
    ],
    [
        ("What is the main job of a charge controller with a small panel and battery?", "It controls charging so the battery is not overcharged or drained back into the panel."),
        ("Why place a fuse on the battery wire?", "It opens the circuit when current is too high and helps prevent overheating."),
        ("In what order do you connect a charge controller?", "Read the panel and battery labels, choose a rated controller and fuse, then wire while covered and unpowered and check polarity."),
        ("What do you say if a friend wants to connect solar panels to the house fuse box?", "Stop. Fixed building wiring, permits and grid connections need a qualified solar installer or electrician."),
    ],
    (
        "A small panel and battery have labels you can read, but you cannot find the controller's current rating. What do you do?",
        "Do not wire it. Get the correct rating from the maker or ask an installer, and use only parts rated for the panel and battery.",
        "A controller or fuse below the rated current can overheat wires and start a fire. Check the rating before any connection.",
    ),
    [
        "Skipping the fuse or using a wire too thin for the current.",
        "Wiring panels in daylight without covering them.",
        "Connecting to a house fuse box or grid without an installer.",
    ],
    [
        "Read the panel and battery volts and amps first.",
        "Choose a controller and fuse rated for those numbers.",
        "Size wires to the current and keep the controller dry and ventilated.",
        "Cover panels and check polarity before connecting.",
        "Call a qualified installer for fixed wiring, permits or uncertain sizing.",
    ],
)

GUIDES["energy-power-audit"] = (
    [
        "An honest power audit starts with real numbers. List each appliance with its watts and hours used per day, then multiply and add to get daily watt-hours. Add a margin for cloudy days and losses in wiring and charging.",
        "Keep low-voltage practice separate from mains loads such as a fridge, freezer, inverter or house wiring. Those need a qualified electrician or solar installer and local permits. Measure and plan on paper before buying any parts.",
    ],
    [
        ("load", "An appliance or device that uses power, such as a light, phone or fridge."),
        ("daily watt-hours", "The energy a device uses in a day, found by multiplying watts by hours."),
        ("mains load", "An appliance or circuit that runs from building wiring and needs a qualified installer."),
        ("power audit", "A written measure of what a home uses each day and which loads need a larger system."),
    ],
    [
        ("What is the first step in an honest home power audit?", "List each load with its watts and hours used per day."),
        ("Should a power audit add extra capacity for cloudy days and losses?", "Yes. Add a margin so the system still works in poor weather."),
        ("In what order do you complete a home power audit?", "List appliances and daily watt-hours, add a margin for clouds and losses, then compare the total with a safe plan or ask an installer."),
        ("Your audit shows a fridge and freezer use most of the power. What is the safest next step?", "Plan a low-voltage learning project for small loads and ask a qualified installer for the fridge and home wiring."),
    ],
    (
        "Your audit shows that a fridge uses more energy in one day than all your small devices together. Can a small low-voltage solar kit run it?",
        "No. Keep the low-voltage kit for small devices and ask a qualified solar installer about the fridge and home wiring.",
        "Large mains appliances need a larger system, an inverter and permits. Mixing them into a small beginner kit is not safe.",
    ),
    [
        "Listing appliances without their watts and hours.",
        "Choosing wires or fuses by guess instead of current.",
        "Planning a breaker panel, inverter or roof connection yourself.",
    ],
    [
        "List five loads with watts and daily hours.",
        "Calculate daily watt-hours and add up the total.",
        "Add a margin for clouds and losses.",
        "Separate low-voltage practice loads from mains loads.",
        "Call a qualified installer for mains, breaker panels, inverters or roof work.",
    ],
)

GUIDES["agriculture-soil-basics"] = (
    [
        "Healthy soil holds water and air, feeds roots and drains well. Check its texture by squeezing moist soil, then look at drainage and pH. Compacted, sticky clay needs organic matter, gentle digging and mulch to improve structure.",
        "Add compost on the surface and cover bare soil with mulch to hold moisture and reduce weeds. Choose plants that suit your soil and water. Wear gloves, use clean known soil and compost, test for lead near old buildings and wash your hands after working.",
    ],
    [
        ("soil texture", "The mix of sand, silt and clay that you can feel when you squeeze moist soil."),
        ("organic matter", "Decayed plant material such as compost that feeds soil life and holds moisture."),
        ("mulch", "A cover of wood chips, straw or leaves that protects the soil surface and holds moisture."),
        ("pH", "A scale that tells you if soil is acidic, neutral or alkaline."),
    ],
    [
        ("What does compacted, sticky clay soil need most?", "Organic matter, gentle digging and mulch to improve structure and drainage."),
        ("Does mulch help soil hold moisture and reduce weeds?", "Yes. A mulch cover keeps the soil surface damp and blocks weed light."),
        ("In what order do you improve a garden bed?", "Test texture, drainage and pH, mix compost on the surface, then plant and cover bare soil with mulch."),
        ("Which three things does a simple soil test check?", "Texture, drainage and pH."),
    ],
    (
        "You dig a garden bed and the soil is sticky clay that holds a puddle for a day. What do you do?",
        "Mix compost on the surface, add mulch and plant crops that suit heavy soil and the water available. Avoid deep hard digging in wet clay.",
        "Organic matter and mulch loosen clay over time. Working wet clay makes it harder, so gentle steps work best.",
    ),
    [
        "Digging wet clay hard and mixing in sand by eye.",
        "Using soil of unknown origin near an old building without testing.",
        "Leaving soil bare so it dries, cracks and erodes.",
    ],
    [
        "Squeeze moist soil to check texture and drainage.",
        "Test pH and note the result.",
        "Mix compost on the surface and cover bare soil with mulch.",
        "Wear gloves and wash hands after working.",
        "Get extension advice for soil of unknown origin or near an old building.",
    ],
)

GUIDES["agriculture-seed-starting"] = (
    [
        "Start seeds in clean containers with a light seed mix that is damp like a wrung-out sponge, never flooded. Plant at the depth on the packet, label each tray with the seed name and date, and keep the mix lightly moist until sprouts appear.",
        "Once seeds sprout, give them enough light. A dark cupboard makes weak, pale stems. Thin crowded seedlings by removing extras so the strongest have room. Keep seed out of reach of children and pets and get advice for treated seed or seed of unknown origin.",
    ],
    [
        ("seed mix", "A light, fine planting mix that holds moisture and lets roots and air move."),
        ("damping off", "A condition where young seedlings rot at the soil line when the mix stays too wet or unclean."),
        ("thin", "Remove extra crowded seedlings so the strongest plant has room to grow."),
        ("seed depth", "How far under the surface a seed is planted, as shown on the packet."),
    ],
    [
        ("How moist should seed mix be?", "Damp like a wrung-out sponge, never flooded."),
        ("In what order do you start a seed tray?", "Fill clean trays with damp seed mix, plant seeds at the right depth and label them, then keep them lightly moist and give light after sprouting."),
        ("Should sprouted seeds stay in a dark cupboard for strong stems?", "No. Sprouts need light, or they grow pale and weak."),
        ("What does thinning mean when seedlings are crowded?", "Removing extra seedlings to leave the strongest and give them room."),
    ],
    (
        "Your seed tray is crowded with small seedlings and a few trays show mold on the surface. What do you do?",
        "Remove the moldy trays, let the healthy trays drain and get more air and light, then thin the crowded seedlings to the strongest plants.",
        "Mold means too much moisture or dirty trays. Thinning and light make the strongest seedlings grow well.",
    ),
    [
        "Watering trays until the mix is flooded.",
        "Keeping labeled seed trays hidden from light after sprouting.",
        "Starting treated seed near children or pets.",
    ],
    [
        "Use clean containers and light seed mix.",
        "Plant at the packet depth and label seed and date.",
        "Keep the mix lightly moist, not flooded.",
        "Give light after sprouting and thin crowded seedlings.",
        "Keep seed away from children and pets and get advice for treated seed.",
    ],
)

GUIDES["agriculture-composting"] = (
    [
        "Compost breaks down kitchen and garden scraps into a dark, crumbly soil food. A healthy pile mixes about half greens and half browns, stays damp and gets turned for air. Dry leaves, cardboard and straw are browns; fresh plant scraps and grass are greens.",
        "Leave meat, oils, dairy and pet waste out of home compost. They bring pests, smells and risky germs. Wear gloves, wash your hands and get local extension help if the pile is moldy, has pests or is too hot to handle.",
    ],
    [
        ("greens", "Fresh plant scraps and grass that add nitrogen and moisture to a compost pile."),
        ("browns", "Dry leaves, cardboard and straw that add carbon and air to a compost pile."),
        ("compost", "Decayed plant material turned into a dark, crumbly soil amendment."),
        ("pathogen", "A germ that can cause illness, which may live in meat and pet waste."),
    ],
    [
        ("Which mix supports healthy compost?", "About half greens and half browns, kept damp and turned."),
        ("In what order do you build and manage a compost pile?", "Collect greens and browns in layers, mix or turn the pile, then check moisture and add browns if it is too wet."),
        ("Do meat, oils and pet waste belong in a home compost bin?", "No. Leave them out because they bring pests, smells and risky germs."),
        ("Which dry materials count as browns in compost?", "Dry leaves, cardboard and straw."),
    ],
    (
        "Your compost pile smells sour, feels soggy and has flies around it. What do you do?",
        "Add more browns like dry leaves or cardboard, turn the pile for air and remove any meat or oily scraps. Wash your hands after handling it.",
        "A wet pile with no air turns sour and attracts pests. Browns and turning restore balance.",
    ),
    [
        "Adding meat, oils or pet waste to home compost.",
        "Leaving the pile soaked with no browns or turning.",
        "Handling compost with bare hands and no hand wash afterward.",
    ],
    [
        "Layer about half greens and half browns.",
        "Turn the pile to add air and keep it damp.",
        "Add browns if the pile is too wet.",
        "Keep meat, oils, dairy and pet waste out.",
        "Wear gloves, wash hands and get extension help for mold, pests or excess heat.",
    ],
)

GUIDES["agriculture-crop-rotation"] = (
    [
        "Crop rotation moves plant families between beds each season. Pests and soil diseases that build up with one crop are disrupted when a different family grows there. Group crops by family, draw a bed map and rotate families before planting.",
        "Leave room for pollinators and easy water access. Keep paths clear and add compost between seasons. Get local extension advice for unfamiliar plants, chemical treatments or heavy soil work that exceeds your hand tools.",
    ],
    [
        ("crop rotation", "Moving crops from different plant families to new beds each season to reduce pests and disease."),
        ("plant family", "A group of related crops, such as tomatoes, peppers and potatoes, that share pests and diseases."),
        ("bed map", "A drawing of the garden that shows which crop family grows in each bed each season."),
        ("pollinator", "An insect, bird or other animal that carries pollen between flowers."),
    ],
    [
        ("Why rotate plant families between garden beds?", "To reduce pests and soil diseases that build up when the same crop grows there every year."),
        ("In what order do you plan a crop rotation?", "List which families you grow, make a bed map for each season, then rotate families and add compost before planting."),
        ("Is planting tomatoes in the same bed every year the best way to stop soil disease?", "No. Rotating families helps break the pest and disease cycle."),
        ("How does grouping crops by plant family help a garden plan?", "Related crops share pests, so grouping them makes rotation and spacing easier to plan."),
    ],
    (
        "You have three beds and want to grow tomatoes, beans and lettuce every year. What do you do?",
        "Draw a bed map and move each plant family to a different bed each season, leaving space for flowers and water access.",
        "Rotation keeps tomato pests and diseases from building up in the same soil. Three beds make a simple yearly cycle.",
    ),
    [
        "Growing the same crop family in one bed every season.",
        "Blocking water access or paths with plants.",
        "Using chemical treatments without local advice.",
    ],
    [
        "Group crops by plant family.",
        "Draw a bed map and rotate families each season.",
        "Add compost before planting.",
        "Leave space for pollinators and easy water access.",
        "Get extension advice for unfamiliar plants or chemical treatments.",
    ],
)

GUIDES["agriculture-seed-saving-records"] = (
    [
        "A season log records planting dates, weather, crop family and yield for each bed. Save seed only from healthy, mature open-pollinated plants of the variety you want to keep. Seed from sick plants or mystery varieties can spread disease and waste a season.",
        "Dry seed fully, then store it in a clean, labeled container in a cool, dry place. Label the crop, date and source. Use your records to choose next year's rotation, and follow local extension and seed-packet advice for anything unusual.",
    ],
    [
        ("open-pollinated", "A crop variety whose seed grows into plants like the parent when kept apart from other varieties."),
        ("season log", "A written record of planting, weather, yield and notes for each garden bed."),
        ("seed drying", "Letting harvested seed lose enough moisture to store safely without mold."),
        ("cross-pollination", "Pollen from a different plant or variety reaching a flower, which changes the seed."),
    ],
    [
        ("Which seed is the best choice to save for next year?", "Seed from healthy, mature open-pollinated plants of the variety you want to keep."),
        ("How should seed be stored after drying?", "Fully dry in a clean, labeled container in a cool, dry place."),
        ("In what order do you save seed from a garden?", "Choose healthy open-pollinated plants to keep, harvest and dry the seed fully, then label it with crop, date and source and store it cool and dry."),
        ("What do you do with seed offered from a squash plant with mottled leaves?", "Decline it. Save seed only from healthy plants and follow local extension guidance."),
    ],
    (
        "A neighbor offers seed from a squash plant that had yellow mottled leaves. What do you do?",
        "Decline the seed and save from healthy plants instead. Ask local extension about any disease concerns.",
        "Mottled leaves can be a sign of disease that passes on in seed. Healthy parent plants give safer seed and a better crop.",
    ),
    [
        "Saving seed from sick, weak or unknown plants.",
        "Storing damp seed in a sealed warm container.",
        "Leaving seed jars unlabeled with no crop or date.",
    ],
    [
        "Keep a simple season log for each bed.",
        "Choose healthy open-pollinated plants for seed.",
        "Harvest mature seed and dry it fully.",
        "Label the crop, date and source and store cool and dry.",
        "Get extension advice before saving or swapping seed from sick or unknown plants.",
    ],
)

GUIDES["food-preservation"] = (
    [
        "Food preservation uses a tested method to stop germs from growing. Choose a current tested canning, freezing or drying recipe from a recognized food-safety or extension source. Wash your hands, jars and produce, and follow the recipe times and temperatures exactly.",
        "Label every jar or package with the date and batch. Store it cool and dry. Discard any jar that is swollen, leaking or smells odd, even if it looks fine. Do not taste food that was left at unsafe temperatures.",
    ],
    [
        ("tested recipe", "A preservation recipe checked by a food-safety authority for safe times, temperatures and acidity."),
        ("botulism", "A serious illness caused by a toxin that can form in low-acid food preserved by an unsafe method."),
        ("batch", "One set of jars or packages made together on the same date."),
    ],
    [
        ("Which is the safest source for a canning or drying recipe?", "Current tested guidance from a recognized food-safety or extension source."),
        ("Is a swollen, leaking or odd-smelling jar safe if you boil it again?", "No. Discard it. Do not taste it."),
        ("In what order do you preserve a small batch?", "Wash hands, jars and produce, follow one tested recipe with correct times, then label with date and store cool and discard spoiled jars."),
        ("What must you write on every stored jar?", "The batch and the date."),
    ],
    (
        "You find a home-canned jar in the pantry that is swollen and leaking. What do you do?",
        "Do not open or taste it. Discard it safely and check the other jars from the same batch.",
        "Swelling and leaks are warning signs of spoilage or dangerous germs. Boiling does not make that jar safe again.",
    ),
    [
        "Using an old family recipe or online guess instead of tested guidance.",
        "Tasting food that was left at room temperature.",
        "Keeping a swollen, leaking or odd-smelling jar.",
    ],
    [
        "Choose one current tested recipe from a trusted source.",
        "Wash hands, jars and produce first.",
        "Follow the recipe time and temperature exactly.",
        "Label every jar with the batch and date and store cool.",
        "Discard any swollen, leaking or odd-smelling jar without tasting.",
    ],
)

GUIDES["food-pantry-planning"] = (
    [
        "Pantry planning starts with what you already have. Check and list stored food, then move the oldest sealed goods to the front. Use the oldest food first, keep dry goods sealed and keep the pantry cool and dry so pests and spoilage stay out.",
        "Plan meals around your inventory before you shop. A simple meal list and a one-shelf inventory cut waste and make a surprise shortage less likely. Discard swollen, leaking or odd-smelling cans and jars, and get local health advice if pests or mold spread.",
    ],
    [
        ("inventory", "A written list of the food you already have stored."),
        ("stock rotation", "Using the oldest food first and putting newer items behind it."),
        ("sealed storage", "Containers with tight lids that keep out air, moisture and pests."),
        ("pantry", "A cool, dry place where shelf-stable food is stored."),
    ],
    [
        ("What is the best way to stop food going to waste?", "Keep a simple inventory and use the oldest sealed food first."),
        ("In what order do you organize a pantry shelf?", "Check and list what you have, move the oldest food to the front, then plan meals around it and reseal dry goods."),
        ("Do dry rice and flour stay fresh longer in sealed containers in a cool, dry place?", "Yes. Sealed, cool and dry storage slows spoilage and pests."),
        ("What does stock rotation mean in a pantry?", "Using the oldest food first so nothing sits until it spoils."),
    ],
    (
        "You find a bag of flour split open at the back of the pantry and a can with a bulging lid. What do you do?",
        "Discard the swollen can and the spoiled flour, clean the shelf, then move the oldest safe goods to the front and keep dry goods sealed.",
        "Pests and swollen cans are not safe to keep. Cleaning and rotating the shelf prevents the next loss.",
    ),
    [
        "Buying more food before checking what is already stored.",
        "Leaving opened dry goods unsealed in a damp place.",
        "Keeping swollen, leaking or odd-smelling cans and jars.",
    ],
    [
        "List what is on the shelf and check dates and condition.",
        "Move the oldest safe goods to the front.",
        "Reseal dry goods and keep the pantry cool and dry.",
        "Plan meals from what you already have.",
        "Discard swollen, leaking or odd-smelling cans and get advice for pests or mold.",
    ],
)

GUIDES["food-safe-handling"] = (
    [
        "The four USDA food-safety steps are clean, separate, cook and chill. Wash hands and surfaces often, keep raw meat apart from ready-to-eat food, cook to a safe internal temperature with a food thermometer and chill leftovers within two hours.",
        "Wash hands with soap and water for at least 20 seconds after touching raw meat, and use a clean board for salad. Do not wash raw chicken under the tap. Keep the fridge at 40 F (4 C) or below and do not eat food left out too long.",
    ],
    [
        ("cross-contamination", "Germs moving from raw food or dirty hands to ready-to-eat food."),
        ("internal temperature", "The heat inside cooked food, checked with a food thermometer."),
        ("ready-to-eat food", "Food you will eat without cooking it again, such as salad or bread."),
        ("danger zone", "The temperature range where food germs multiply fast, so food should not sit there."),
    ],
    [
        ("Which list matches the USDA food-safety steps?", "Clean, separate, cook, chill."),
        ("Should you wash raw chicken under the tap before cooking it?", "No. Washing raw chicken spreads germs around the sink and kitchen."),
        ("After cutting raw chicken, what should you do first before touching salad?", "Wash hands for at least 20 seconds and use a clean board."),
        ("In what order do you cook and store raw meat safely?", "Keep raw meat separate from ready food, cook to a safe internal temperature with a thermometer, then chill leftovers within two hours."),
    ],
    (
        "You finish cutting raw chicken and reach for lettuce on the same board. What do you do?",
        "Stop. Wash hands for at least 20 seconds and use a clean board for the lettuce, then cook the chicken to a safe internal temperature.",
        "Raw chicken germs move to ready food on hands and boards. Clean and separate steps stop the spread.",
    ),
    [
        "Washing raw meat under the tap.",
        "Using the same board for raw meat and salad without washing.",
        "Leaving cooked food out at room temperature for hours.",
    ],
    [
        "Wash hands and surfaces for at least 20 seconds.",
        "Keep raw food separate from ready-to-eat food.",
        "Cook to a safe internal temperature with a thermometer.",
        "Chill leftovers within two hours.",
        "Keep the fridge at 40 F (4 C) or below.",
    ],
)

GUIDES["food-storage-waste-audit"] = (
    [
        "A two-week food plan starts with what is already stored. Check every item for dates and damage, move the oldest safe items to the front and plan meals before you buy more. Using the oldest safe food first is called first in, first out.",
        "Keep a simple waste note for one week. Write down what spoils and why. Discard any can or jar that is swollen, leaking, dented or odd-smelling. Do not taste food left at unsafe temperatures, and get medical advice if someone becomes ill.",
    ],
    [
        ("first in, first out", "Using the oldest safe food first and putting newer food behind it."),
        ("waste audit", "A simple list of what food is thrown out and why, used to plan better."),
        ("meal plan", "A short list of meals built from the food you already store."),
    ],
    [
        ("What is the best first step for a two-week food plan?", "List what is already stored and check dates and condition."),
        ("What is using the oldest safe food first called?", "First in, first out."),
        ("In what order do you run a storage audit?", "Check every item for damage and dates, move the oldest safe items to the front, then plan meals and write what spoiled."),
        ("What do you do with a swollen can at the back of the shelf?", "Set it aside, do not eat it and discard it safely."),
    ],
    (
        "You find a swollen can at the back of the pantry shelf during your audit. What do you do?",
        "Do not open or eat it. Discard it safely, check other cans nearby and adjust your meal plan for the rest of the shelf.",
        "A swollen can can hold dangerous germs. Discarding it and checking the shelf keeps the rest of the food safe.",
    ),
    [
        "Buying food before checking what is already stored.",
        "Ignoring cans that are swollen, leaking or dented.",
        "Tasting leftovers that were left out at room temperature.",
    ],
    [
        "Check every stored item for dates and damage.",
        "Move the oldest safe items to the front.",
        "Plan meals from stored food before buying more.",
        "Keep a one-week waste note.",
        "Discard swollen, leaking or odd-smelling cans and jars.",
    ],
)
