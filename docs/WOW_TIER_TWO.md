# Wow Tier 2, Part 1

This batch adds five local-first tools that build on the phone-hub architecture
and the existing safety-card pattern. Everything stays local, free, and
offline: no accounts, API keys, telemetry, cloud, uploads, prices, checkout, or
automatic deletions. OffGrid controls no drone, vehicle, trailer, or equipment.
All state is stored privately under `.offgrid/wow/` in the workspace.

## Phone-hub architecture

The phone remains the local vision and brain hub from round fifteen. These
tools stay phone-hub ready without needing a tested phone model for their core
work:

- Clone of the User works from typed recording text only. It does not need the
  phone camera or NPU.
- Predict the Breakdown works from typed service records only. It reads no
  sensors and does not use the phone.
- Drone Delivery plans with typed pad names, distance, wind, and payload. It
  does not use the phone camera, an app, or a radio link.
- Camp Packs Itself works from typed counts and a fixed packing order. It reads
  no sensors.
- Rig Spotter gives typed guidance steps. It uses no camera, radar, or sensor
  from the phone or the vehicle.

Where a phone-hub camera path is used later, the existing hub-mode test and
simulation gate still applies. These five tools add no new phone control.

## 1. Clone of the User (`offgrid user-clone`)

Any person can be set up as a local clone. Every answer is labeled as an AI
clone, uses only that person's own saved recordings, and shows a citation for
each quoted sentence. No model, network, or cloud service is used.

- `configure "NAME" --consent [--owner "YOU"]` sets up a person. Explicit
  consent is required. Each person has separate recordings, so one person's
  words are never used for another person.
- `add-recording "NAME" "Title" --text "..." [--recorded-on DATE]` saves local
  recording text. Future dates are refused.
- `ask "NAME" "Question" [--limit 3]` finds matching sentences in that person's
  recordings and quotes them with `[rec-N]` citations. If nothing matches, it
  says so, returns no citations, and invents no answer. The answer text is the
  person's own recorded sentence, not generated content.
- `revoke "NAME"` turns consent off. New recordings and questions are refused,
  but saved recordings and queries are kept and never deleted. Running
  `configure --consent` again restores the clone.
- `recordings "NAME"` and `status` show local state.
- Limit: this is an AI clone, not the real person. It does not give consent,
  medical, legal, or financial advice, and it does not place calls.

## 2. Predict the Breakdown (`offgrid predict-breakdown`)

A plain rule-based risk estimate from the equipment records you enter.

- `add-equipment "NAME" --kind generator|battery|pump|vehicle|appliance|other [--installed-on DATE] [--expected-life-years 10] [--service-interval-days 180]`
  saves one piece of equipment.
- `record "NAME" service|repair|symptom|runtime [--at DATE] [--runtime-hours N] [--severity low|medium|high] [--note TEXT]`
  adds a local record. Runtime hours are only for runtime events, and symptom
  severity defaults to medium. Event dates cannot be in the future or before
  the install date.
- `predict "NAME"` scores five factors to 100 points: age against expected life
  (up to 40), days past the service interval (up to 30), repair count (up to
  15), recent symptoms in the last 90 days (up to 20), and logged runtime hours
  (up to 10). Levels are `HIGH` at 60 or more, `MEDIUM` at 30 to 59, and `LOW`
  below 30. The window is an estimate from your records only: within 30 days,
  within 90 days, or no early failure signal.
- `status` lists equipment and the last prediction.
- Limit: this is not a certified prediction. It does not read sensors, control
  equipment, or replace the maker's manual or a qualified technician.

## 3. Drone Delivery (`offgrid drone-delivery`)

Pad-to-pad first, staged, and gated on a current legal check. Planning only.

- `configure --home-pad "A" --dest-pad "B" --distance-m 800 --aircraft "MODEL" [--max-payload-kg 2] [--max-wind-mph 20] [--beyond-visual-line-of-sight] [--over-people] [--controlled-airspace] [--airspace-authorized] [--night] [--anti-collision-lights]`
  saves one route. Pads must differ. Distance is 10 to 5000 m and maximum
  payload is 0.1 to 5 kg.
- `law-check --source-url https://... --checked-on DATE --confirmed` saves a
  dated check of current FAA or local drone rules. The link must be https, the
  date cannot be in the future, and the check goes stale after 180 days.
- `plan [--payload-kg 0] [--wind-mph 0]` returns `BLOCKED` with plain reasons,
  or `READY_STAGE_ONE_EMPTY_PAD_TO_PAD` for an empty flight, or
  `READY_STAGE_TWO_PACKAGE_PAD_TO_PAD` for a package flight. Blockers include
  a missing or stale rules check, beyond-visual-line-of-sight, overflight of
  people, controlled airspace without your own authorization, night without
  anti-collision lights, payload or wind over the limits, and a package flight
  before a passed stage-one flight.
- `record-flight 1|2 --passed|--failed [--note TEXT] [--at DATE]` records a
  real flight result. Stage two needs a passed stage one first.
- `status` shows the route, rule-check age, and stage state.
- Limit: it does not arm, fly, or control an aircraft, does not request
  airspace authorization, and gives no legal advice or flight clearance.
  Follow current FAA Part 107 and local rules.

## 4. Camp Packs Itself (`offgrid camp-pack`)

A local packing sequencer, verification, and interlock checklist.

- `plan "Trip" [--people 1] [--days 1] [--mode tent|rv|cabin]` builds a pack in
  a fixed safe order with scaled amounts: water at 2 liters per person per day,
  food at 1 person-day per person per day, one headlamp per person, and the
  rest as single items. `tent` mode adds a shelter and sleeping bags.
- `next` shows the next unpacked item in sequence.
- `pack ITEM_ID` marks one item packed. Interlocks refuse an item until its
  prerequisites are packed: stove needs its fuel canister and lighter, water
  filter needs water, and the CO alarm and headlamps need batteries.
- `verify` checks that every item is packed, interlocks hold, water and food
  meet the needed amounts, and the CO alarm, first aid kit, and trip plan with
  emergency contacts are packed. It reports `READY TO LEAVE` only when every
  check passes.
- `status` lists saved packs. A new plan becomes the active pack, and old packs
  stay listed.
- Limit: it does not pack items or control hardware. Keep fuel out of living
  space, use the CO alarm as directed, and follow the safety cards.

## 5. Rig Spotter (`offgrid rig-spotter`)

Guidance first. No autonomous driving claim.

- `configure [--vehicle rv|van|truck|car|trailer] [--height-ft 11] [--width-ft 8.5] [--length-ft 30] [--trailer-ft 0]`
  saves measured rig size.
- `plan straight_back|left_turn|right_turn|parking|departure [--no-spotter]`
  returns a spotter plan with plain signals, positions, and STOP words. With a
  spotter the verdict is `SPOTTER_GUIDED`. Without one it is
  `GET_OUT_AND_LOOK_OR_WAIT_FOR_SPOTTER` and it gives no self-spotting or
  autonomous backing steps.
- `clearance 12` compares an overhead clearance with the rig height. It
  returns `GO` when at least one foot of margin remains, `STOP_LOW_MARGIN`
  under one foot, and `STOP_WILL_HIT` when the clearance is below the rig
  height.
- `status` and `history` show saved plans.
- Every plan states `autonomous_driving: false`, `controls_vehicle: false`, and
  `cameras_or_sensors_used: false`. Limit: it steers, brakes, and drives
  nothing. The driver stays responsible and must stop on STOP or when the
  spotter is not visible.

## Safety cards

Three local safety cards were added with official https sources checked on
2026-12-21: `user_clone`, `drone_delivery`, and `rig_spotter`, part of the
39-card set. Each has a hazard why, signs to recognize, safe steps, a `STOP AND GET HELP` line,
and checked sources. Aliases: `clone`, `ai_clone`, and `user_clone` point to
`user_clone`; `drone` and `drone_delivery` to `drone_delivery`; `spotter`,
`rig_spotter`, and `backing` to `rig_spotter`. Predict the Breakdown reuses
`machinery` and `electrical`. Camp Packs Itself reuses `propane` and
`carbon_monoxide`.

## State and limits

All state lives privately under `.offgrid/wow/` in the workspace. No tool in
this batch calls the network, uses an account or API key, sends telemetry,
stores payment details, shows prices, or deletes user data. No tool controls
hardware. Follow current official sources, local rules, and qualified people.
