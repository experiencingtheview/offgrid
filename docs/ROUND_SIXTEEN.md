# Round sixteen follow-ups

Round sixteen adds five local-first household and vehicle safety tools from the
next ranked follow-up list. They stay free, MIT, and offline, with no accounts,
API keys, telemetry, cloud calls, uploads, prices, checkout, hardware control,
and deletions. Every command accepts `--workspace DIR` after its flags. State
is stored under `.offgrid/round16/` with private permissions. These are new
modules and commands; earlier round modules are not changed.

Ranked build list for this batch:

1. Household Shutoff Map (`offgrid shutoff-map`) - highest safety value before
   an emergency, because a gas leak, flood, or sparking panel needs a known
   shutoff and a stop line.
2. Household Emergency Communication and Reunification Plan
   (`offgrid family-plan`) - keeps people connected without relying on a cloud
   contact list.
3. Wood Heat and Chimney Safety Planner (`offgrid wood-heat`) - seasonal house
   fire and carbon monoxide checks from real sweep and moisture records.
4. Towing and Payload Margin Planner (`offgrid tow-plan`) - arithmetic safety
   checks for trailer weight, payload, GCWR, and tongue weight.
5. Deep Pantry Rotation (`offgrid pantry-rotation`) - food and water stock
   rotation with honest assumptions and no calorie guesswork.

Five new safety cards were added to `offgrid/safety_cards.py` (39 cards total):
`shutoffs`, `family_plan`, `towing`, `wood_heat`, and `pantry`. Each has the
hazard why, signs to recognize, safe steps, a **STOP AND GET HELP** line, and
official https sources checked on 2026-12-23. OffGrid does not fetch those
pages at runtime. Check current local rules and the current edition of any
standard.

## 1. Household Shutoff Map (`offgrid shutoff-map`)

```console
offgrid shutoff-map record water "Under the kitchen sink"
offgrid shutoff-map record electric "Garage panel, left side"
offgrid shutoff-map record gas "Outside meter, east wall" --notes "wrench on hook"
offgrid shutoff-map label "Kitchen outlets" "Breaker 4"
offgrid shutoff-map status
offgrid shutoff-map card shutoff-card.md
```

- Stores where the main water valve, electric main breaker, and gas meter
  valve are, plus plain labels for breakers and valves. A utility with no
  service can be marked `--not-applicable`; confirm that with the utility or
  landlord first.
- `status` shows `ready` only when all three utilities are recorded or marked
  not applicable. `missing_steps` says what is still open.
- `card` writes a new Markdown card and refuses to overwrite an existing file.
  It includes the gas-leak steps: get everyone out first, do not touch
  electrical switches or use a phone inside, call from a safe place, and only
  a qualified professional may turn gas back on.
- **Limit:** OffGrid never turns off a utility, calls a utility, or replaces
  local utility instructions. Never practice turning off the gas meter valve.
- State: `.offgrid/round16/shutoff_map.json`. Safety card: `shutoffs`.

## 2. Household Emergency Communication and Reunification Plan (`offgrid family-plan`)

```console
offgrid family-plan start "Hillside household" --consent
offgrid family-plan member "Sam" "555-0101" --role "parent"
offgrid family-plan member "Alex" "555-0102" --role "teen"
offgrid family-plan contact "Pat, out of town" "555-0199"
offgrid family-plan meeting --near-home "Oak Street library" --outside-neighborhood "County fairgrounds"
offgrid family-plan checkin "Everyone texts Pat after school or work. If separated, go to the nearest meeting place."
offgrid family-plan status
offgrid family-plan show
offgrid family-plan card family-card.md
offgrid family-plan revoke
```

- Explicit consent (`--consent`) is required before saving any household
  contact or plan. Without it the command refuses.
- The plan stores household members and contact methods, one out-of-area
  contact, two meeting places, and a check-in plan. Status is `ready` only when
  at least two members, the out-of-area contact, both meeting places, and the
  check-in plan are recorded.
- `card` prints a paper copy for wallets, backpacks, and emergency kits, and
  refuses to overwrite an existing file. Text first; phone lines may be busy.
- `revoke` sets consent off, hides plan details in `status`, and blocks `show`
  and `card` until the plan is enabled again with `--consent`. Saved records
  stay on this device. Nothing is deleted, uploaded, sent, or tracked.
- **Limit:** This is a local planning record, not a messaging service or
  location tracker. For danger, injury, or a missing person, call your local
  emergency number.
- State: `.offgrid/round16/family_plan.json`. Safety card: `family_plan`.

## 3. Wood Heat and Chimney Safety Planner (`offgrid wood-heat`)

```console
offgrid wood-heat setup --appliance wood_stove --chimney masonry \
  --clearances-confirmed --co-alarm --smoke-alarm
offgrid wood-heat sweep 2026-12-20 "Ridge Chimney Co"
offgrid wood-heat wood --moisture 16 --seasoned-months 9 --measured-on 2026-12-20
offgrid wood-heat status
offgrid wood-heat checklist
```

- Records the appliance type, chimney type, confirmed manufacturer clearances,
  working smoke and carbon monoxide alarms, the last professional inspection or
  sweep, and a wood moisture reading with seasoning time.
- `status` returns `READY`, `CAUTION`, or `NOT_READY`. Missing clearances or
  alarms, a missing or overdue annual sweep, or wood above 20% moisture are
  stop items. Wood near 20%, an untested moisture reading, unknown seasoning
  time, under six months of seasoning, or a sweep due within 30 days are
  caution items.
- `checklist` prints the seasonal checklist: annual professional inspection
  and sweep, manufacturer clearances, smoke and CO alarms, dry wood at or
  below 20% moisture, wood storage off the ground with only the top covered,
  no flammable liquids, open damper until the fire is out and ashes are cold,
  and ashes in a metal can with a metal lid outside away from buildings.
- **Limit:** Records are your own notes. OffGrid does not inspect a chimney,
  test an alarm, light a fire, or control a stove. For a chimney fire or CO
  symptoms, get everyone outside to fresh air and call your local emergency
  number.
- State: `.offgrid/round16/wood_heat.json`. Safety card: `wood_heat`.

## 4. Towing and Payload Margin Planner (`offgrid tow-plan`)

```console
offgrid tow-plan check --vehicle-gvwr 7000 --vehicle-curb-weight 5000 \
  --max-tow-rating 7000 --max-tongue-rating 700 --trailer-weight 5500 \
  --tongue-weight 600 --cargo-weight 700 --vehicle-gcwr 13000 \
  --trailer-gvwr 6000 --unit lb
```

- Computes payload capacity (`GVWR - curb weight`), payload used (vehicle
  cargo and passengers plus tongue weight), remaining payload, margin, tongue
  weight as a percentage of loaded trailer weight, trailer weight margin
  against the tow rating, combined weight against GCWR, and loaded trailer
  weight against trailer GVWR when entered.
- `STOP` means a rating is exceeded, payload is negative, the tongue weight is
  over its rating, or tongue weight is outside a stable 10-15% target and in
  the stop range. `CAUTION` means margin is under 10%, tongue weight is outside
  10-15%, or GCWR was not entered. `PASS` requires all entered checks to pass
  and GCWR to be entered. The CLI exits 0 only for `PASS` and 1 for `CAUTION`,
  `STOP`, or invalid input.
- Uses only numbers you enter, in one unit (`lb` or `kg`). It does not convert
  or verify ratings, weigh a vehicle, control brakes or axles, or give legal
  advice.
- **Limit:** Confirm real loaded weights at a certified scale and follow the
  vehicle door label, trailer plate, owner manual, and local towing rules.
- No state is stored; the report prints or returns JSON. Safety card: `towing`.

## 5. Deep Pantry Rotation (`offgrid pantry-rotation`)

```console
offgrid pantry-rotation household 4 --pets 1
offgrid pantry-rotation add "Canned beans" --category canned --quantity 12 --unit cans \
  --best-by 2028-06-01 --location "Shelf A" --target 12
offgrid pantry-rotation add "Stored water" --category water --quantity 40 --unit liters \
  --best-by 2028-06-01 --location "Cool closet"
offgrid pantry-rotation use item-1 --quantity 2
offgrid pantry-rotation status
```

- Stores household people and pets, shelf-stable food and water quantities,
  best-by dates, storage locations, and optional low-stock target quantities.
  Water accepts liters or gallons and converts to gallons internally for the
  water-day estimate. No prices are stored or shown.
- `status` returns `READY`, `CAUTION`, or `NOT_READY`. Missing household size,
  under 3 days of water, or no food recorded are stop items. Water under 14
  days, items past best-by, items reaching best-by within 30 days, items below
  target, or items without a best-by date are caution items.
- Rotation order lists oldest best-by date first. Water math uses 1 gallon
  (about 3.8 liters) per person and per pet per day, with 3 days as the
  minimum and 14 days as a stronger goal. No calorie or nutrition estimate is
  made.
- `use` reduces quantity and records usage, refuses to go below zero, and keeps
  the item record even when quantity reaches zero. Nothing is deleted.
- **Limit:** Local records only. OffGrid does not certify food safety, monitor
  temperature, or replace local health advice. When in doubt, throw it out.
- State: `.offgrid/round16/pantry_rotation.json`. Safety card: `pantry`.

## Limits and shared behavior

- Every tool is local-only: no network code, no accounts, no API keys, no
  telemetry, no cloud, no uploads, no checkout, no prices, and no file
  deletion. Printable cards are written only to a new local path.
- State files for shutoff map, household plan, wood heat, and pantry rotation
  use private permissions under `.offgrid/round16/`.
- All five tools include their safety card in reports and JSON, with hazard
  why, signs, safe steps, a stop line, and official sources.
- OffGrid does not call emergency services, send messages, track people, turn
  utilities on or off, inspect chimneys, control vehicles, or certify food and
  water safety.
- Regression tests: `tests/test_round16_gate.py`,
  `tests/test_round16_tools.py`, and `tests/test_round16_cli.py`.
