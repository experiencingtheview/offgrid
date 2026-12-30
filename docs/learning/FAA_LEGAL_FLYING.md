# FAA legal flying: TRUST, Part 107, registration, Remote ID, sub-250 g myth and airspace

Status box for this guide (30 December 2026):

- **Shipped in OffGrid:** offline FAA legal notes in `offgrid overwatch
  drone-note`; a local drone fleet planner with geofence, waypoint, altitude
  (up to 120 m), speed, distance, battery reserve and preflight checks; a
  read-only telemetry snapshot reader; refusal of every drone command.
- **Partial:** the preflight "failsafe and return-to-home" check only asks you
  to confirm the setting in the real controller. OffGrid does not test or
  change a real failsafe.
- **Roadmap - not shipped:** registration wizard, TRUST course or certificate
  storage, Remote ID support, airspace map, LAANC or B4UFLY lookup, flight
  logging to the FAA. These do not exist in OffGrid.

This is educational content. It is not legal advice. Rules differ by country
and by state, city, park or property. The FAA rules below are the U.S. rules.
Check the official FAA page and local rules before every flight.

## Who this is for and what you can do after

For a person who wants to fly a small drone legally and safely. After this
guide you can:

- Tell recreational flying (49 USC 44809) from work flying (Part 107).
- Take TRUST, register when required and show proof.
- Explain the sub-250 g exception correctly, including what it does not exempt.
- Read the airspace class around a site and get authorization when required.
- Use OffGrid's local drone planner without mistaking it for legal clearance.

## Key terms in plain words

- **sUAS**: a small unmanned aircraft system, such as a camera drone under 55
  lb (25 kg) flown under Part 107.
- **Recreational exception (49 USC 44809)**: the U.S. law that lets hobby
  flyers fly without Part 107 when all of its conditions are met, including
  flying purely for fun and following a community-based safety guideline.
- **TRUST**: The Recreational UAS Safety Test. A free safety knowledge test
  for recreational flyers. Keep proof of completion.
- **Part 107**: the FAA rule for civil (work, business, research, inspection,
  paid or unpaid) small drone flights. Needs a remote pilot certificate.
- **Registration number**: the FAA number you mark on the drone. Check the
  current FAA page for the fee and renewal period.
- **Remote ID**: a "digital license plate" broadcast that identifies a drone
  in flight when the rule applies.
- **Class G**: uncontrolled airspace. Class B, C, D and the surface part of
  Class E are controlled airspace and need FAA authorization.
- **VLOS**: visual line of sight with your own eyes, or with a co-located
  visual observer who can see the drone and talk to you.
- **Geofence**: a software limit, a centre point and a radius, that should keep
  a planned route inside a chosen area. It is a planning aid, not permission to
  fly.

## Beginner path (Level 0 and Level 1)

### Level 0: the five-minute first win

1. Ask one question: **Is this flight fun only, or is it for work?** Fun only
   can fit the recreational exception. Any work, business, farming, mapping
   for pay or research flight goes under Part 107.
2. If it is recreational, plan to take **TRUST** first and keep the proof. The
   test is free and online. OffGrid does not give TRUST. Use the official link
   in Sources.
3. Check the drone weight. At **250 grams (0.55 lb) or more**, a recreational
   pilot must register the drone with the FAA and mark the registration number
   on the outside. Under 250 g does not mean "no rules". See the myth section
   below.
4. Open the FAA B4UFLY site or app and check the exact launch spot. In Class G
   under 400 ft a recreational pilot can fly without airspace authorization.
   Inside controlled airspace, get authorization first.
5. Keep the drone in sight, stay below 400 ft in Class G, stay clear of manned
   aircraft, and never fly over people, emergency scenes or crowds.
6. Open OffGrid's Overwatch drone note for an offline reminder:
   `offgrid overwatch drone-note`. It prints the legal list and refuses any
   drone command.

### Level 1: turn the rules into a preflight habit

1. Write a one-page site card: launch point, max height, geofence centre and
   radius, expected airspace class, sunrise/sunset, nearest people and
   property, emergency landing spot.
2. Take TRUST (if recreational) and save the proof locally. Do not post the
   certificate number in public.
3. Register the drone if it is 250 g or more (or if it is flown under Part
   107, which requires registration regardless of weight - confirm on the FAA
   registration page). Mark the number outside and store the certificate.
4. Install the Remote ID rule check on the FAA page. Decide whether your drone
   broadcasts Remote ID, needs a module, or is in a limited exception. If the
   rule applies, test that the broadcast works before you fly.
5. Check B4UFLY for the site. If it is controlled airspace, request
   authorization through LAANC or the FAA DroneZone. Save the approval text and
   time window. Do not fly without it.
6. Use OffGrid's Command Center **Security & Drone Center - Drones** as a
   planning notebook only:
   - add a simulator or quadcopter record;
   - set a geofence centre and radius;
   - plan waypoints inside the geofence, at 1 to 120 m altitude;
   - run preflight and read every failed line, especially battery reserve
     (default 20 percent), link, at least 6 GPS satellites, home point and the
     failsafe confirmation line;
   - run a simulator or dry run. No real drone is contacted by default.
7. Print or export the mission report for your paper file. Remember: OffGrid
   does not file anything with the FAA and does not give airspace clearance.

## Experienced skip-ahead (Level 2 and Level 3)

### Level 2: tighten decisions and edges

- **Recreational edge cases.** Paid photography, roof inspection for a
  neighbour, farm mapping, search help requested by a sheriff, or posting
  monetized video with flight as the point can all take you outside the pure
  recreational exception. If anything smells like work, use Part 107.
- **Part 107 basics.** A remote pilot certificate is required. Study the rules
  directly in 14 CFR Part 107: VLOS, max 400 ft AGL (above ground level) with
  the rule's structure allowance, no careless or reckless operation, right of
  way rules, crew roles, waivers for things such as flying more than one drone
  at once or operations outside the normal limits. Recurrent training is
  required to stay current - check the current FAA page for the cycle.
- **Remote ID.** Learn the three ways a drone can comply: standard broadcast,
  a Remote ID module, or an FAA-recognized identification area (FRIA) for
  community-based sites. Check current FAA pages for exceptions such as
  home-built drones.
- **Airspace.** Class B, C, D and Class E surface areas need authorization.
  Class G below 400 ft is the usual recreational space. Watch for temporary
  flight restrictions (TFRs), nearby airports, heliports, wildfire and rescue
  aircraft, and special use airspace. Check NOTAMs or the official FAA tool.
- **OffGrid preflight as a cross-check.** Use the read-only telemetry bridge
  (one GET, private-LAN or loopback JSON) to pull battery, satellites, link
  state, home point, position, altitude and heading into preflight. OffGrid
  never arms, takes off, uploads a mission or parses MAVLink. A stale snapshot
  is marked stale. It is a second pair of eyes, not the controller.
- **Waivers.** More than one drone at once, night operations under the normal
  Part 107 limits (check whether anti-collision lighting is required or a
  waiver is still needed), and flight over people need careful reading of Part
  107 and the waiver process. Do not assume "I filed it" means "it is granted".

### Level 3: teach it, drill it and keep records

- Run a 20-minute kitchen-table drill: draft a mission for a known field,
  record the airspace class, draw the geofence, compute a battery reserve, and
  use the Overwatch drone note to check yourself.
- Have a second person review the plan and challenge the "fun vs work"
  decision.
- Keep a local flight folder: site card, authorization text, TRUST proof,
  registration certificate, Remote ID status, weights, battery log and any
  incident notes. Keep it on your machine.
- Teach back the five-line legal check: **fun or work, TRUST, registered or
  not, Remote ID or not, airspace and authorization.**

## Recall check (answers below)

1. A 240 g drone flown purely for fun in a park: which of these is still
   required - registration, TRUST, or Remote ID?
2. A drone flyer takes 40 dollars to photograph a roof for a real estate
   agent. Which rule set applies?
3. Is Class C airspace allowed for a recreational flight without
   authorization?
4. What is the maximum height in Class G for a recreational flight?
5. Does OffGrid's drone preflight clear you legally to fly?

**Answers**

1. TRUST is still required. A recreational drone under 250 g (0.55 lb) does not
   need registration under the recreational exception, and Remote ID applies
   to drones that require registration or were produced after 16 September
   2022 - check the FAA page for your exact drone. Rules such as VLOS, height
   and airspace still apply.
2. Part 107, the work rule. A remote pilot certificate and a registered drone
   are needed.
3. No. Controlled airspace needs FAA authorization first.
4. At or below 400 feet in Class G airspace.
5. No. OffGrid is a local planner. It does not grant airspace authorization,
   check TFRs, or verify your certificate. You must do the official checks.

## The sub-250 g myth

The myth: "Under 250 g means it is not a real drone and there are no rules."

The truth:

- Under the U.S. recreational exception, a drone under 250 g (0.55 lb) does
  not need FAA registration. That is one narrow exception, not a free pass.
- TRUST is still required for recreational flyers, and proof must be carried.
- VLOS, at or below 400 ft in Class G, no interference with aircraft, no
  endangerment, and controlled airspace authorization still apply.
- Remote ID applies based on the FAA rule and your drone, not just weight.
- Flying for work under Part 107 requires registration regardless of weight,
  and the remote pilot certificate always applies.
- Local privacy, park, city and property rules apply to every weight.

## Field task

Make a one-page flight card for a place you know:

1. Weigh the drone, or find its stated takeoff weight.
2. Mark fun-only or work on the card.
3. Copy the current FAA B4UFLY result for the launch point.
4. Write the geofence centre, radius and max height.
5. Write the TRUST status, registration number location (not the full number on
   a shared card), Remote ID status and the airspace authorization status.
6. Run `offgrid overwatch drone-note` and compare it with your card.
7. Run the Command Center Drones preflight on a simulator mission and list
   each failed check.

No flight is needed for this task. Keep the card local.

## Teach-back

Explain to a partner, in one minute and without notes:

- when TRUST applies;
- when Part 107 applies;
- why under 250 g is not "no rules";
- what authorization you need for a Class B or C site;
- one thing OffGrid does not do.

A strong answer names the exact rules and says plainly where OffGrid stops.

## Spaced-review prompts

1. In two days: list the five legal checks before a recreational flight.
2. In seven days: explain the difference between a geofence and an airspace
   authorization.

## Common mistakes

- Downloading a "registration wizard" or airspace feature that OffGrid does
  not have. Register at FAA DroneZone and check airspace at FAA B4UFLY or
  LAANC.
- Treating a passed OffGrid preflight as legal clearance.
- Assuming a drone under 250 g needs nothing at all.
- Filing a waiver and flying before the FAA grants it.
- Forgetting that a paid, business, farm or research flight can be Part 107
  even when the amount is small.
- Flying near an emergency scene where manned aircraft are working.

## Safety block

- **Hazard.** Drone flight can strike people, property, manned aircraft or
  emergency responders; lithium batteries can catch fire; a lost link or bad
  return-to-home height can bring the drone down where people are.
- **Recognize.** Manned aircraft or helicopters nearby; crowds, roads or
  emergency vehicles below; wind, rain or low battery warnings; satellites
  below the minimum or no home point; a swollen, hot or damaged battery; a
  drone that is not where you expect; loss of VLOS.
- **Procedure.** Preflight the drone and battery, check B4UFLY and local rules,
  set a geofence and reserve, keep VLOS, keep below the legal height, give way
  to all aircraft, use a visual observer when needed, land before the reserve
  gets low, and store and charge batteries safely on a non-flammable surface.
- **Stop line.** Stop at once and land safely if any manned aircraft
  approaches, if you lose VLOS, if the drone enters a crowd or forbidden area,
  or if the battery is swelling, hot or smoking. Move away from a smoking
  battery and call emergency services for fire; do not touch a burning or
  swollen lithium battery. For an emergency, call local emergency services;
  never rely on OffGrid or a drone to dispatch help.

## Privacy line

Photos, video, Remote ID broadcast, flight logs and home coordinates can
reveal people, neighbours' property and your own routines. Fly with consent
where people or private land are involved, check local privacy laws, keep
flight records on your own machine, and never publish a neighbour's land,
faces or address without permission. OffGrid stores the drone registry
privately under `.offgrid/command-center/drones.json`.

## Not built yet: roadmap notes

These are plans only. None exists in OffGrid today.

- **Registration wizard.** A local checklist that walks through the official
  FAA DroneZone steps, records the certificate and stores the renewal date. It
  would never sign in to the FAA site or submit data by itself. Gate: clear
  text that the official site is the only place registration happens; no
  network calls.
- **TRUST tracker.** A note with the completion date and proof location, not a
  copy of the test and not a certificate issuer.
- **Remote ID helper.** A checklist and status note. OffGrid would not
  broadcast or receive Remote ID without vetted hardware and legal review.
- **Airspace checklist.** A local site card with the B4UFLY result copied by
  the owner, with a time stamp and stale warning. No live FAA feed, no LAANC
  submission.

## Sources (offline metadata; checked 2026-12-30, review 2027-06-30)

- Federal Aviation Administration (FAA), *Recreational Flyers & Community-Based
  Organizations*, https://www.faa.gov/uas/recreational_flyers. Supports:
  registration at 250 g (0.55 lb) or more, TRUST, VLOS or co-located observer,
  give way to aircraft, controlled airspace authorization, 400 ft in Class G,
  Remote ID when required, never endanger the airspace system.
- FAA, *What To Know About Drones*,
  https://www.faa.gov/newsroom/what-know-about-drones. Supports: basic safety
  knowledge test, below 400 ft, in sight, avoid other aircraft, Part 107 for
  work or business, waiver for more than one drone at once, registration over
  about half a pound and marking the number.
- FAA, *The Recreational UAS Safety Test (TRUST)*,
  https://www.faa.gov/uas/getting_started/trust.
- FAA, *Register Your Drone*,
  https://www.faa.gov/uas/getting_started/registration and the FAA DroneZone
  at https://faadronezone.faa.gov/.
- FAA, *Remote ID*, https://www.faa.gov/uas/getting_started/remote_id.
- FAA, *Part 107*, https://www.faa.gov/uas/commercial_operators/part_107 and
  the rule at https://www.ecfr.gov/current/title-14/chapter-I/subchapter-F/part-107.
- FAA, *Where to Fly / B4UFLY*, https://www.faa.gov/uas/getting_started/fly_right.
- 49 U.S.C. 44809, *Exception for limited recreational operations of unmanned
  aircraft*, https://www.law.cornell.edu/uscode/text/49/44809 (public copy of
  the U.S. Code; use the official U.S. Code for legal work).
- OffGrid docs: [CONTROL_CENTER.md](../CONTROL_CENTER.md) (Security & Drone
  Center), [FIELD_TOOLS.md](../FIELD_TOOLS.md) section 48 (Overwatch and
  `drone-note`). OffGrid source: `offgrid/field_overwatch.py`,
  `offgrid/drone_center.py`, `offgrid/drone_telemetry.py`,
  `offgrid/field_sources.py` (`faa-recreational-flyers`, `faa-drones`).
