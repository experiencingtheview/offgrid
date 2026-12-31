# Round four local-first tools

Round four adds ten local-first tools for salvage, batteries, vehicle clearance,
caregiving, solar loads, water quality, pantry rotation, fire readiness, quiet
hours, and bartering. They are free, MIT, and offline, with no accounts, API
keys, telemetry, cloud calls, uploads, prices, payments, checkout, hardware
control, or deletions. All ten store private local state under
`.offgrid/round4/` and never upload, sync, or remove your records.

They run local, free, and offline. Each command accepts `--workspace DIR` and
`--json`. These modules and commands are new; earlier rounds are unchanged.

Safety notes use the existing 39-card set from `offgrid/safety_cards.py` (39
cards total). No new cards are added. Each card still has its official https
sources; OffGrid does not fetch those pages at runtime. Follow the current
local rules and the maker's instructions for your equipment.

## Shared rules

- **Local-first, no telemetry.** No network calls, no accounts, no API keys, no
  uploads, and no background sending. State files are private (`0600` where the
  operating system supports it) and live under `.offgrid/round4/`.
- **Corrupt state stays put.** If a state file is not valid JSON or not a JSON
  object, a command stops with a plain message and leaves the file unchanged.
  Back up or move the file yourself; OffGrid never deletes or rewrites it
  silently.
- **Explicit revocable consent.** Caregiver Check-In, Quiet Guardian, and Barter
  Board refuse to save personal details without `--consent`. Revoking consent
  hides details and blocks new personal entries while keeping saved records.
  Enabling again needs `--consent`, refreshes the consent time, and keeps an
  append-only `consent_events` list of every enable and revoke timestamp.
- **Safety stop-lines.** Every tool prints a safety card, including a **STOP AND
  GET HELP** line. Where a stop item applies, tools say STOP or DO NOT USE in
  plain words. They do not give medical, legal, or certified safety advice.
- **Plain language and honest limits.** Each result states what it did, what it
  did not do, and which numbers are assumptions or records you entered.
- **No silent deletion.** Lists and history keep closed, zero-quantity, expired,
  and revoked records. There is no remove or purge command. Card files refuse to
  overwrite an existing path.

## 1. Salvage Safety Passport (`offgrid salvage-passport`)

```console
offgrid salvage-passport add "Old bench grinder" --source "Barn cleanout" --use "Shop grinding" --hazards electrical,rotating
offgrid salvage-passport check item-1 visual pass --by Sam --date 2026-12-28
offgrid salvage-passport check item-1 function pass --by Sam
offgrid salvage-passport check item-1 safety pass --by "A. Electric" --qualified
offgrid salvage-passport show item-1
offgrid salvage-passport card item-1 grinder-passport.md
offgrid salvage-passport list
```

- Records item name, source, intended use, hazards, and checks.
- High-risk hazards (electrical, fuel, pressure, lifting, rotating, structural)
  need a passing safety check marked `--qualified` before the item is READY.
  An unknown hazard or any failed check is DO_NOT_USE. Missing visual,
  function, or safety checks is INSPECT.
- Honest limit: this is your own record, not a safety certification. OffGrid
  does not test, repair, price, or certify salvaged items.

## 2. Second-Life Battery Grader (`offgrid second-life-battery`)

```console
offgrid second-life-battery grade "House battery" --chemistry agm --nominal-v 12 --rated-ah 100 --measured-ah 82 --rested-v 12.7 --condition good
offgrid second-life-battery show battery-1
offgrid second-life-battery history
```

- Uses only the rated Ah and measured Ah you enter from a capacity test, plus
  condition and resting voltage. Capacity below 60% is RETIRE; 60-69.9% is
  GRADE_C; 70-79.9% is GRADE_B; 80% or more is GRADE_A. A worn condition caps
  the grade at B.
- Swollen, leaking, or damaged condition is DO_NOT_USE. A rested voltage below
  half of nominal is also DO_NOT_USE. No capacity result is INSPECT.
- Honest limit: OffGrid does not test or charge batteries, and does not verify
  the test rate, temperature, or cut-off voltage. Recycle batteries safely and
  follow the maker.

## 3. Rig Clearance Scout (`offgrid rig-clearance`)

```console
offgrid rig-clearance rig --height-ft 11.5 --width-ft 8.5 --weight-lb 14000 --margin-in 6
offgrid rig-clearance add "Route 9 bridge" "Mile 12" --height-ft 12.5 --width-ft 9 --weight-lb 20000 --source sign --checked-on 2026-12-20
offgrid rig-clearance check
offgrid rig-clearance list
```

- Compares your recorded rig height, width, and weight against posted limits
  from your notes, with the safety margin you set.
- CLEAR means the recorded limits clear with your margin. CAUTION means some
  limits are missing or unverified. STOP means the rig exceeds a recorded
  limit.
- Honest limit: local arithmetic only. It reads no sensors, uses no GPS or live
  map data, and controls no vehicle. Signs and measurements can be wrong: get
  out and look, use a spotter, or wait when unsure.

## 4. Caregiver Check-In (`offgrid caregiver-checkin`)

```console
offgrid caregiver-checkin start "Ruth" --consent --interval-hours 24 --window-hours 2
offgrid caregiver-checkin contact "Pat" "555-0100"
offgrid caregiver-checkin log ok --note "Talked on the phone"
offgrid caregiver-checkin status
offgrid caregiver-checkin card checkin-card.md
offgrid caregiver-checkin revoke
```

- Needs `--consent` before saving the plan, contact, or notes. `revoke` hides
  details and blocks new logs and cards while keeping saved records.
- Status is OK, DUE, OVERDUE, NEEDS_HELP, NO_ANSWER, or REVOKED. `needs_help`
  and `no_answer` add a stop line to call local emergency services when someone
  may be in danger.
- Honest limit: OffGrid does not call, text, track location, or monitor a
  person. This is not a medical device or an emergency service. For danger or a
  medical emergency, call your local emergency number.

## 5. Solar Load-Shedder (`offgrid solar-shed`)

```console
offgrid solar-shed add "Fridge" --watts 60 --hours 8 --priority critical
offgrid solar-shed add "Freezer" --watts 80 --hours 6 --priority normal
offgrid solar-shed add "Water heater" --watts 1200 --hours 1 --priority optional
offgrid solar-shed list
offgrid solar-shed plan --battery-wh 4000 --soc 80 --reserve-soc 30 --solar-w 600 --sun-hours 4
```

- Adds recorded loads in watts and hours per day, then compares daily load with
  a solar estimate (watts times sun hours) and the usable battery slice above
  your reserve.
- Verdicts: SURPLUS, BATTERY_COVERED (one-day buffer only), SHED with a shed
  order, CRITICAL when even shedding all non-critical loads leaves a gap, or
  STOP when the battery is below reserve.
- Shed order drops optional loads first, then normal loads, largest daily Wh
  first within the same priority. Critical loads are never scheduled to shed.
- Honest limit: planning arithmetic only. It does not switch loads, trip
  breakers, control an inverter, read a meter, or model weather, battery age,
  temperature, or inverter losses. Keep medical or life-support loads on a
  separate safe supply.

## 6. Water Quality Log (`offgrid water-quality-log`)

```console
offgrid water-quality-log record "Rain barrel" --ph 7.2 --turbidity 0.8 --chlorine 0.4 --bacteria absent --on 2026-12-28
offgrid water-quality-log record "Well" --bacteria present
offgrid water-quality-log history "Rain barrel"
offgrid water-quality-log status
```

- Stores pH, turbidity in NTU, free chlorine in ppm, and bacteria result
  (`absent`, `present`, or `not_tested`) with date, source, and notes.
- Flags compare readings with general planning ranges: pH 6.5 to 8.5, turbidity
  1 NTU or lower, and free chlorine 0.2 to 4.0 ppm. A bacteria result of
  `present` is STOP (DO NOT DRINK). Missing bacteria test or out-of-range
  readings are REVIEW. In-range readings are IN_RANGE, never "safe".
- Honest limit: local readings only. OffGrid does not test or treat water and
  never certifies water as safe. Local rules and source types differ; use a
  certified lab for important decisions.

## 7. Pantry Rotation Brain (`offgrid pantry-brain`)

```console
offgrid pantry-brain household 2 --pets 1
offgrid pantry-brain add "Rice" 5 lb --best-by 2027-06-01 --target 4
offgrid pantry-brain add "Stored water" 12 gallons --category water
offgrid pantry-brain use pantry-1 1
offgrid pantry-brain status
```

- A use-first rotation plan sorted by best-by urgency, then unknown dates. It
  flags expired items, items due within 30 days, missing best-by dates, low
  stock against your targets, and water days at 1 gallon per person or pet per
  day (a 3-day planning line, with a 14-day building goal).
- Uses a separate store at `.offgrid/round4/pantry_brain.json`. It does not read,
  merge, or migrate the earlier `pantry-rotation` store
  (`.offgrid/round16/pantry_rotation.json`).
- Honest limit: no prices, no calorie estimates, and no food-safety
  certification. Follow labels and local food-safety rules. Do not eat food
  from bulging, leaking, or badly smelling cans. Zero-quantity records are kept.

## 8. Fire-Ready Checklist (`offgrid fire-ready`)

```console
offgrid fire-ready setup --smoke-alarms --smoke-tested-on 2026-12-20 --co-alarm --co-tested-on 2026-12-20 --extinguisher --extinguisher-checked-on 2026-12-01 --two-ways-out --meeting-place "Mailbox by the road" --drill-on 2026-11-15
offgrid fire-ready status
offgrid fire-ready checklist
```

- Records smoke alarms, CO alarm, extinguisher, two ways out, meeting place,
  and home drill. Alarms and drill are due every 180 days; extinguisher visual
  check is due every 365 days; items within 30 days of a limit are CAUTION.
  Missing or overdue items keep the result NOT_READY.
- Honest limit: a self-check record only. OffGrid does not test alarms, inspect
  extinguishers, call emergency services, or fight fires. If there is smoke or
  fire, get out, stay out, and call your local emergency number.

## 9. Quiet Guardian (`offgrid quiet-guardian`)

```console
offgrid quiet-guardian start --quiet-start 22:00 --quiet-end 07:00 --label "Site 12" --consent
offgrid quiet-guardian log --level medium --what "Loud music" --at 2026-12-28T23:15:00
offgrid quiet-guardian status --as-of 2026-12-28T23:30:00
offgrid quiet-guardian script
offgrid quiet-guardian revoke
```

- Needs `--consent` before saving the quiet-hours plan and noise notes. Records
  no audio or camera data. `revoke` hides details and blocks notes and scripts
  while keeping saved records.
- Status shows whether the timestamp is inside quiet hours and counts notes in
  the last 7 days. A high note or three or more notes recommends ESCALATE
  (contact landlord, park office, or local authority; do not confront). One or
  two low or medium notes recommend a calm reminder once.
- Honest limit: OffGrid sends nothing, contacts nobody, reads no time zone (the
  timestamp you give or UTC is used), and never tells you to confront anyone.
  For danger or an emergency, call your local emergency number.

## 10. Barter Board (`offgrid barter-board`)

```console
offgrid barter-board start "Ridge barter board" --consent
offgrid barter-board add offer "Extra hand tools" --details "Spanners and a level" --contact "Site 12 porch" --expires-on 2027-01-31
offgrid barter-board add want "Dry firewood" --details "Hardwood, split" --contact "Site 9"
offgrid barter-board list
offgrid barter-board match
offgrid barter-board close listing-1 --note "Traded for dry wood"
offgrid barter-board status
offgrid barter-board revoke
```

- Needs `--consent` before saving board listings and contact details. There are
  no price, money, or payment fields. `revoke` hides details and contacts and
  blocks new listings while keeping saved records. Closed listings stay on the
  board and can be closed only once.
- Local matching compares shared item and detail words between open offers and
  wants. It sends no messages and does not share contacts automatically.
- Honest limit: shared-word matches only, not proper matching or vetting. Meet
  in a public place if you can, bring a friend if you can, inspect goods before
  trading, and keep personal details minimal. OffGrid does not handle money or
  guarantee any trade.

## Related tools with separate local state

- `pantry-brain` (`.offgrid/round4/pantry_brain.json`) and `pantry-rotation`
  (`.offgrid/round16/pantry_rotation.json`) are separate. No records are copied.
- `quiet-guardian` (`.offgrid/round4/quiet_guardian.json`) and `quiet`
  (`.offgrid/field/quiet.json`) are separate. `quiet` controls OffGrid notice
  quiet hours; `quiet-guardian` records nearby-noise notes and boundary scripts.
- `solar-shed` is a local plan with its own load list; it does not change or
  read `power-plan` or `power` data.
- `rig-clearance` stores its own rig profile and route records. It does not
  read maps, GPS, sensors, or vehicle systems.

## Tests and checks

Round four gate tests check that modules contain no network, payment, or delete
code, state lives under `.offgrid/round4`, all commands are in `--help`, consent
and revoke behave as described, card files refuse to overwrite, corrupt state is
left unchanged, safety cards include a **STOP AND GET HELP** line, and docs,
README, CHANGELOG, and packaging list include `docs/ROUND_FOUR.md`.

No Netlify production deploy is part of this round. Previews only when asked.
