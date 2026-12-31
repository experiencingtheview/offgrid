# Round Twelve: Community, Safety, and System Follow-Ups

Round twelve adds ten local-first tools in build order 4, 7, 10 first, then
the rest. It reuses existing safety cards, alert routing, and the round ten
state pattern while keeping its own state. Everything stays local, free, and
offline: no accounts, API keys, telemetry, cloud, uploads, or automatic
deletions.

## Priority 4. Elder Fall Watch (`offgrid elder-fall-watch`)

Privacy-first fall watch with no private-space cameras.

- `configure "Name" --consent [--interval-hours 12] [--sensors ...] [--placement bed_pressure=bedroom]`
  saves the watch. The monitored person must give explicit consent. Any
  camera, video, audio, or microphone sensor or room name is refused
  everywhere, and especially in private spaces such as a bedroom or bathroom.
  Only non-camera sensors are allowed: `bed_pressure`, `chair_pressure`,
  `floor_mat`, `wearable_button`, `door_contact`, and `living_room_motion`.
- `revoke` turns the watch off and keeps saved check-ins and events. Consent
  can be given again later. After revoke, `check-in` and `event` are refused
  until a new `configure --consent` is recorded.
- `check-in [--at ISO] [--note TEXT]` records that the person said they are
  OK. Check-in times must increase and cannot be in the future.
- `watch` evaluates the latest check-in. Inside the interval is `checked_in`;
  up to twice the interval is `check_in_due`; past twice the interval is
  `missed_check_in`, which records one local in-app alert per missed check-in
  with key `elder_fall_watch`. A missing or quiet sensor is unknown, never
  fine.
- `event fall|button_press|no_motion|help_request [--note TEXT]` records a
  local alert and prints safe response steps. A suspected head, neck, back, or
  hip injury after a fall is a call-your-local-emergency-number item. Do not
  move the person quickly unless there is immediate danger.
- `resolve EVENT_ID --resolution TEXT` closes an open event with a written
  record.
- `status` and `history` show the local state. No video, audio, or location is
  stored, and OffGrid sends no message or call by itself. This is not medical
  advice.

## Priority 7. Microgrid Fairness Engine (`offgrid microgrid-fairness`)

Shared solar metering and fair allocation, local only.

- `new "Camp solar" [--rule equal|shares|usage|contribution] [--reserve-pct N]`
  opens a microgrid ledger. The reserve is a percent of the pool kept back
  before distribution.
- `use GRID_ID_OR_NAME` switches the active ledger, so earlier ledgers stay
  readable after you start another one. `new` makes the new ledger active.
- `add-member "Name" [--share 1] [--contributed-kwh N]` adds a member. Names
  are unique.
- `record YYYY-MM --produced-kwh N --usage "Sam=30,Joe=20" [--grid-import-kwh N] [--grid-export-kwh N]`
  saves one month. Usage is required for every member. Export cannot be more
  than production plus import. A month can be recorded only once per ledger.
- The shared pool is production plus grid import minus grid export. The
  reserve is removed, then the rest is split by the chosen rule's weights
  (equal, agreed shares, metered use, or recorded contribution). Each member's
  share is capped at their own metered use. Unused share goes back and is
  shared fairly with the other members by the same rule; extra use is the
  member's own shortfall. If weight data is all zero, the tool says it falls
  back to equal weights.
- `statement YYYY-MM`, `status`, and `list` show local results.
- Limit: energy allocation only. It collects no money, controls no hardware,
  reads no meters, and is not legal or utility advice. Records stay local.

## Priority 10. Annual System Audit (`offgrid annual-audit`)

- `start --year 2026` opens one yearly checklist across five categories:
  backups, batteries, sensors, skills, and legacy. Ten checks cover a tested
  restore, a separate backup copy, battery health, smoke and CO alarms, sensor
  comparison and cleaning, an emergency drill, safety card review, legacy plan
  review, and trusted contacts and keys.
- `done ITEM_ID [--note TEXT]` marks one check done. All checks done marks the
  audit complete and sets the next due date 365 days later. Only one audit is
  open at a time, and a year can be recorded only once. The year must be four
  whole digits from 2000 to 2100, such as 2026.
- `status` shows progress, the due date, and an overdue flag. An open audit
  older than 365 days is overdue and never shown as complete. `history` lists
  saved audits.
- Each item names a matching safety card. OffGrid does not test hardware, read
  a backup, replace a battery, or contact anyone. The audit is a local
  checklist, not a certified inspection. Nothing is deleted.

## 1. Dust Storm Guardian (`offgrid dust-storm`)

- `configure "Home" [--watch-vis 3] [--warning-vis 1] [--danger-vis 0.25] [--wind-warning 55] [--sealed-room-ready]`
  saves local visibility and wind limits. Limits must satisfy watch > warning
  > danger. These are your local limits, not official thresholds.
- `record --visibility-mi N [--wind-mph N] [--pm25 N] [--observed-at ISO]`
  saves a reading. Reading times must increase and cannot be in the future.
- `watch` checks the latest reading. Levels are `normal`, `watch`, `warning`,
  `danger`, and `unknown`. A reading older than 180 minutes is `unknown`,
  never safe. Warning or danger records one local alert per reading and level
  with key `dust_storm`.
- Steps cover going indoors, sealing one room with damp towels, bringing pets
  in, wearing a fitted N95 if you must go out, and the NWS vehicle steps: pull
  off the pavement as far as possible, stop, turn off all lights, set the
  parking brake, and keep your foot off the brake so tail lights are not lit.
- Limit: it does not fetch weather or official warnings, and it is not an
  official dust storm warning. Follow official alerts and local officials.

## 2. Community Seed Vault (`offgrid seed-vault`)

- `add-lot "Beans" beans --quantity 20 --unit packets [--owner NAME] [--shareable] [--treated] [--moisture 8] [--stored-on DATE] [--location TEXT]`
  saves a local seed lot. `--treated` seed can never be marked shareable.
- `test LOT_ID --germinated N --tested N [--tested-on DATE] [--note TEXT]`
  saves a germination test. Under 70% is `LOW_VIABILITY`.
- `withdraw LOT_ID --quantity N [--for-sharing --rule-checked-on DATE --rule-source https://... --recipient NAME]`
  subtracts stock. Sharing is refused for treated or non-shareable lots and
  needs a current (365-day) https local-rules check. Withdrawals are added to a
  local log.
- `list` and `status` show lots, stock, last germination result, and whether a
  retest is due after 365 days. No seed is shared automatically. Treated seed
  is never shared. Follow current local seed-sharing and plant-health rules.

## 3. Roof Rainwater Quality Tester (`offgrid rainwater-quality`)

- `assess --roof metal|tile|concrete|asphalt_shingle|wood_shingle|unknown [--first-flush] [--lab-verified] [--e-coli-detected] [--coliform-detected] [--turbidity NTU] [--ph N] [--lead PPB] [--nitrate MG_L] [--sampled-on DATE]`
  saves a local screen of results you already have.
- Verdicts: `CONTAMINATION_DETECTED` for E. coli or total coliform, then
  `ACTION_REQUIRED` for lead above 15 ppb or nitrate above 10 mg/L, then
  `TREAT_AND_RETEST` for pH outside 6.5 to 8.5, turbidity above 1 NTU, risky
  roof material, or no first-flush diverter, then `UNTREATED_UNKNOWN` when
  results are missing or not lab verified, and finally
  `ADVISORY_ONLY_GET_HEALTH_DEPARTMENT_ADVICE` when recorded lab values are
  within the screen limits. Even that last state is not a certificate.
- `potable_certified` is always false. The tool does not test water, make
  water safe, or give treatment doses. Ask your local health department and a
  certified lab before drinking, cooking, or bathing with it.

## 5. Workshop Dust & Fume Guard (`offgrid workshop-air`)

- `assess ACTIVITY [--ventilation none|open_door|fan_window|local_exhaust|outdoor] [--ppe none|dust_mask|n95|respirator] [--enclosed]`
  screens wood and metal dust, welding, solvent and spray paint, epoxy, and
  cleaner mixing.
- `mixing_cleaners` is always refused (`REFUSED_DO_NOT_MIX`). Fume-making or
  unvented enclosed work is stopped (`STOP_DO_NOT_START`). Work with no local
  exhaust gets `NEEDS_LOCAL_EXHAUST` or `IMPROVE_VENTILATION`. A dust mask or
  N95 used for fumes gets `USE_CORRECT_RESPIRATOR`. Local exhaust with the
  right PPE gets `CONTROL_IN_PLACE_CHECK_AGAIN`, which still says the controls
  are not a certified exposure level.
- `history` and `status` show saved screens. The tool does not measure your air
  and does not replace a qualified ventilation or occupational-safety check.

## 6. Fishing & Foraging Log (`offgrid fishing-foraging`)

- `check-rules "Creek" --source-url https://... [--checked-on DATE] [--kind fish|foraging|both]`
  records a dated local-rules check for one place. The source must be https
  and the date cannot be in the future.
- `log fish trout "Creek" [--count 1] [--release] [--notes TEXT]` or
  `log foraging berries "Creek" --confident-id ...` saves a harvest entry. A
  kept foraging entry needs `--confident-id`, because you must never eat a wild
  plant or fungus unless you are sure of its identity. The entry needs a rule
  check for that place and kind within 365 days of the harvest date.
- Fish entries remind you to check local fish consumption advisories; foraging
  entries remind you to wash food, avoid contaminated or sprayed ground, and
  cook warm dishes until steaming hot.
- `list` and `status` show the local log. This is your record, not a legal
  permit, identification, or food-safety check.

## 8. Vehicle Escape & Recovery Coach (`offgrid vehicle-escape`)

- `plan SITUATION --safety-ack [--vehicle car|van|rv|truck|other] [--surface sand|mud|snow|rock|gravel|water] [--alone] [--winch]`
  gives plain steps. Situations: `stuck`, `high_center`, `flat_tire`, `water`,
  and `buried`. The safety gate requires `--safety-ack`: rated recovery points
  and gear only, keep people out of the line, never go under a vehicle held
  only by a jack, and never enter moving or rising water.
- `water` returns `EMERGENCY_GET_OUT`: leave moving or rising water and reach
  high ground, call your local emergency number if trapped.
- `flat_tire` returns `JACK_AND_STANDS_ONLY`: firm level ground, chocks, jack
  only to lift, rated jack stands before any part of a person goes under, and
  no one inside the vehicle. Alone, on a slope, or in traffic: call for help.
- Stuck and buried plans cover traction aids, rated points, the 2 to 3 times
  weight pull estimate, clear zones, and never using a tow ball or tie-down.
  A winch plan adds rated line and hardware, never using a stretch strap as a
  winch line, a dampener, gloves, and no one in the line.
- `history` and `status` show saved plans. It controls no vehicle and gives no
  recovery rating for your gear.

## 9. Story-to-Lesson Converter (`offgrid story-lesson`)

- `draft "Story title" --story-text "..." [--told-by NAME] [--lesson-title TEXT]`
  builds a local lesson draft from the story's own sentences only. No AI or
  network is used, and no facts or steps are invented. It scans a fixed hazard
  word list and attaches matching safety cards with their stop lines and safe
  steps.
- A draft starts as `NEEDS_SAFETY_REVIEW` and is blocked from export.
- `review lesson-1 --reviewer "Name" [--approve] [--safety-card-ack] --notes "..."`
  records a named review. If a hazard was detected, `--safety-card-ack` is
  required. Approval sets `APPROVED_FOR_USE`; without `--approve` it sets
  `CHANGES_REQUESTED`.
- `revise lesson-1 NEW_TEXT [--story-title TEXT] [--lesson-title TEXT]`
  rewrites the story text, rebuilds key points and hazards, and returns the
  lesson to `NEEDS_SAFETY_REVIEW`. It must be reviewed and approved again
  before export; the earlier review records are kept.
- `list`, `show`, and `status` read local lessons.
- `export lesson-1 NEW.md` writes an approved lesson to a new Markdown file and
  refuses to overwrite. OffGrid does not upload or publish it. Review is a
  local record, not a licence or safety certification.

## Safety cards

Seven local safety cards were added with official https sources checked on
2026-12-21: `dust_storm`, `elder_fall`, `workshop_air`, `vehicle_recovery`,
`seed_vault`, `foraging`, and `annual_audit`. The full set now has 39 cards.
Each has a hazard why, signs to recognize, safe steps, a `STOP AND GET HELP` line, and
checked sources. Aliases: `dust`/`duststorm` point to `dust_storm`,
`fall_watch`/`elder_fall`/`fall_alert` to `elder_fall`,
`wood_dust`/`fumes`/`ventilation` to `workshop_air`,
`recovery`/`winch`/`jacking` to `vehicle_recovery`, `seed`/`seeds` to
`seed_vault`, `fish`/`forage` to `foraging`, and `audit`/`yearly` to
`annual_audit`. The microgrid engine reuses the existing `electrical` card,
the rainwater screen reuses `rainwater`, and the story lesson reuses
`mentoring`.

## State and limits

All state is stored privately under `.offgrid/round12/` in the workspace and
is local to that workspace. Round twelve reuses existing safety cards and alert
routing. `seed-vault` keeps its own records in `.offgrid/round12/seed_vault.json`;
it does not read or migrate `offgrid seeds` (`.offgrid/field/seeds.json`). OffGrid controls no hardware, fetches no weather or official
warnings, uploads nothing, and gives no certified electrical, medical, legal,
food-safety, plant-health, or recovery authority. Follow local officials,
qualified people, and current official sources.
