# Round Ten: Community, Safety, and Private Memory Follow-Ups

Round ten adds ten local-first tools in build order 4, 5, 9 first, then the
rest. It reuses existing safety, alert routing, evacuation, and voice modules
and keeps its own state. Everything stays local, free, and offline: no
accounts, API keys, telemetry, cloud, uploads, or automatic deletions. An
explicit menu choice picks the priority tools first.

## Priority 4. River & Arroyo Watch (`offgrid river-watch`)

You enter water-level readings from a fixed local mark or safe sensor. The
tool computes the rise rate from the two newest readings and compares it with
limits you set.

- `configure "Oak Creek" "Bridge mark" --bankfull-cm 80 --danger-cm 120`
  saves your local marks, watch/danger rise rates, and rain limit. These are
  your local choices, not official flood stages.
- `record 90 [--observed-at ISO] [--rain-mm N] [--notes TEXT]` saves a
  reading. Observation times must increase and cannot be in the future.
- `watch` evaluates the latest reading. Levels are `normal`, `watch`,
  `warning`, `danger`, and `unknown`. A latest reading older than 120 minutes
  is `unknown`, never safe.
- On `warning` or `danger`, a local in-app alert is recorded through the
  existing alert routing with key `river_watch_flood`. The same reading and
  level do not record a second alert. OffGrid sends no message by itself.
- Links to the existing flood evacuation drill status and flood safety card.
- `status` and `history` show local status and readings.
- Limit: it does not fetch weather, river gauges, or official warnings. It is
  not an official flood warning. Follow official alerts and local officials.

## Priority 5. Fermentation & Preservation Coach (`offgrid fermentation-coach`)

Strict sourced safety with no invented recipes, processing times, pressure
settings, or acidity numbers.

- `plan FOOD METHOD` refuses oven, open-kettle, microwave, dishwasher, and sun
  canning. It refuses boiling-water canning for low-acid vegetables, meat,
  fish, and soup or stock. It gives tested-recipe gates for pressure canning,
  pickling, fermenting, drying, freezing, and root-cellaring.
- `log FOOD METHOD --source-url https://... --checked-on YYYY-MM-DD` saves a
  batch only for an allowed method and a current recipe source. The source
  must be https on an official agency (.gov), NCHFP, or university extension
  (.edu) host. The checked date cannot be in the future or older than 365
  days.
- Outputs cite USDA/NCHFP, CDC, FDA, and NIFA sources checked on 2026-12-21.
- `batches` and `status` show local batch logs.
- Limit: OffGrid does not verify the recipe process. Use a current tested
  recipe and follow it exactly. When in doubt, throw it out.

## Priority 9. Elder Tech Translator (`offgrid elder-translator`)

- Fixed local glossary of 21 common tech terms with short plain sentences and
  big steps. No AI, account, or internet.
- `translate "How do I use Wi-Fi?"` looks up the phrase. Unknown terms say so
  and give a safe next step. Scam, password, link, QR, and two-step sign-in
  entries include a scam and password warning.
- `--speak` uses the existing local voice engine and plainly reports when no
  voice engine is installed. It never claims speech happened.
- `topics` lists all glossary words.
- `page --output NEW.html` writes a self-contained offline page with large
  text and big buttons, visible focus, high contrast, and reduced-motion
  support. It has no external links, styles, or scripts. Browser speech uses
  the device's own speech engine only when one exists; otherwise the page
  shows large text. It refuses to overwrite an existing file.
- `status` is not a separate action; use `translate` or `topics`.

## 1. Solar Panel Doctor (`offgrid solar-panel-doctor`)

- `check --watts W --volts V --amps A --sun full|partial|low|unknown --safety-ack`
  compares meter readings with the panel label and gives a plain verdict:
  `OK`, `NO_OUTPUT`, `LOW_VOC`, `CHECK_SYSTEM_VOLTAGE`, `CHECK_SPEC_OR_SUN`,
  `UNDERPERFORMING`, `LOW_OUTPUT`, or `NEEDS_FULL_SUN_CHECK`. Optional
  `--vmp`, `--imp`, `--voc`, `--measured-voc`, and `--condition` refine it.
- The safe measurement gate requires `--safety-ack`: keep the panel dry, do
  not climb on a roof, and use a qualified person for live DC wiring.
- Saves each diagnosis locally, with no automatic deletion, and shows the solar panel safety card.
- Limit: it is a planning guess from your readings, not a certified
  electrical test, and it controls no hardware or meter.

## 2. Insect & Pest ID + Response (`offgrid pest-response`)

- `list` shows pest ids.
- `identify --traits wings,bites,standing_water --where yard` matches traits
  you pick to a shortlist of at most three common pests. Confidence is capped
  at 75% and the result is never a certain ID. Unknown matches fall back to
  `unknown`.
- `respond PEST [--exposed] [--breathing-trouble] [--embedded] [--droppings] [--heavy]`
  gives safe response steps. Trouble breathing or severe sting reactions are
  an `EMERGENCY`; an attached tick is `SEE_A_CLINICIAN`; rodent droppings
  start with "do not sweep or vacuum".
- No photos are taken or stored. Not medical advice and not a pesticide guide.
  Use only EPA-registered products exactly as the label says, or ask a
  qualified professional.

## 3. Community Tool Library Heavy Edition (`offgrid tool-library`)

- `add-tool "Table saw" --category power --required-card machinery --max-loan-days 7`
  adds a heavy tool by default. Use `--light` for tools that do not need
  sign-off.
- `sign-off "Sam" tool-1 --skill "..." --signed-by "Zach" --safety-card-ack [--expires-on DATE]`
  records a named person's skill sign-off. The safety-card acknowledgement is
  required. Expiry must be after today and within two years (default 180
  days).
- `checkout tool-1 "Sam" --signoff-id signoff-1 --due-on DATE` requires a
  current sign-off for that borrower and tool when the tool is heavy. The due
  date must be after today, within the loan limit, and not after the sign-off
  expiry.
- `return tool-1 --condition good|needs_clean|damaged` records condition.
  Damaged tools go to `maintenance` and cannot be lent until repaired.
- `repair tool-1 --note "what was fixed"` marks the tool available again.
- `list` and `status` show tools, sign-offs, and loans locally.
- Limit: a sign-off is a local record, not a licence. It does not replace
  training, the manual, or local law.

## 6. Vehicle Winterization / Desertization (`offgrid vehicle-seasons`)

- `plan` previews and `start` opens a checklist for `--mode winter|desert`,
  `--vehicle car|van|rv|truck|other`, with optional `--has-water-system`,
  `--pets`, and `--sleeps-inside`.
- Winter adds a water-system freeze item, pet cold item, and CO sleeping item
  when chosen, plus a never-idle-in-a-closed-space item. Desert adds water,
  heat safety, shade/breakdown gear, flash-flood warning items, and safe
  cooling choices.
- `done ITEM_ID [--note TEXT]` marks one item done. All items done completes
  the plan. Only one open plan is allowed at a time.
- `status` shows progress. Uses the existing vehicle-dwelling and
  carbon-monoxide safety cards.
- Limit: a checklist does not replace the vehicle manual or a qualified
  mechanic.

## 7. Memory Lane Mapper (`offgrid memory-lane`)

- `add-place "Old porch" --description "..." --lat 40.1 --lon -105.2` stores a
  private place. Latitude and longitude are optional and must be given
  together. Duplicate place names are refused.
- `add-story --place "Old porch" --title "..." --body "..." [--told-by "..."] [--year 1978]`
  stores a private story for a place.
- `list` and `show PLACE` read local records.
- `export NEW.md [--include-coordinates]` writes a new local Markdown story
  book. It refuses to overwrite. Coordinates are left out by default and
  included only when you ask. It is a private local copy; OffGrid never
  uploads, publishes, or uses a map service.

## 8. Scavenged Solar Array Builder (`offgrid solar-array-builder`)

- `new "Camp array" --max-voc 100 [--max-amps 20]` opens a project with your
  controller's maximum DC input voltage and optional maximum current.
- `add-panel "Old 100W" --watts 100 --vmp 18 --imp 5.5 --voc 22 [--isc 6]`
  adds a panel. Add `--isc` for every panel if you want parallel strings.
- `build` sorts panels first and groups them only when every pair in the group
  has rated Vmp and Imp within 5% of each other, so neither input order nor a
  chain of near matches can widen the group beyond 5%. Each group gets its own
  controller or MPPT input. Cold Voc is estimated as worst panel Voc x 1.25,
  and cold current as worst panel Isc x 1.25. The series count is limited by
  the controller voltage limit and the group size.
- Parallel strings are used only when you set `--max-amps` and give Isc for
  every panel in the group. Otherwise only one string is used and the group is
  marked `current_limit_unknown` or `isc_unknown`. A group whose cold Voc or
  cold Isc is above the controller limit is marked `controller_too_small` or
  `controller_current_too_small` and is not used. Full strings use equal panel
  counts; leftovers are left unused instead of mixing string lengths.
- `list` and `show` read local projects.
- Limit: planning only, not a wiring diagram, permit, or code approval. It
  controls no hardware. A qualified installer must check the real array,
  wiring, fuses, disconnects, and controller limits.

## 10. OffGrid Census (`offgrid offgrid-census`)

- `enable --consent` records explicit opt-in. Without `--consent` it refuses.
- `submit --household ... --setting ... --power ... --water ... --connection ...`
  stores one anonymous local response from fixed coarse choices only. Unknown
  or free-text values are refused. No names, contact details, exact location,
  device ids, or free text are collected.
- `status` shows consent and local response. `report` shows local aggregate
  counts; a withdrawn response is excluded. `revoke` revokes consent and marks
  the local response withdrawn without deleting it. If you opt in again, the
  old response stays withdrawn; submit new choices to replace the withdrawn
  response with a new anonymous response id.
- `export NEW.md` writes a local aggregate summary and refuses to overwrite.
- Limit: this is not an online census. OffGrid has no census server, sends no
  telemetry, and uploads nothing. Share the exported file only if you choose.

## Safety cards

Four local safety cards were added with official https sources checked on
2026-12-21: `solar_panel`, `pest_response`, `preservation`, and `elder_tech`
(passwords, scams, and tech help). The full set now has 39 cards. Each has hazard why, signs
to recognize, safe steps, a `STOP AND GET HELP` line, and checked sources.
The Elder Tech Translator uses the registered `elder_tech` card and prints its
sources with every safety answer. Aliases: `panel`/`pv` point to
`solar_panel`, `pest`/`bugs` to `pest_response`, `canning`/`ferment`/
`preserving` to `preservation`, and `scam`/`scams`/`password`/`tech_help` to
`elder_tech`.

## State and limits

All state is stored privately under `.offgrid/round10/` in the workspace and
is local to that workspace. Round ten reuses existing safety cards, alert
routing, evacuation drills, and voice modules. `tool-library` keeps its own
records in `.offgrid/round10/tool_library.json`; it does not read or migrate
`offgrid tools` (`.offgrid/field/tools.json`). OffGrid does not control
hardware, fetch weather or official warnings, upload data, or act as a
certified electrical, medical, legal, or food-safety authority. The
big-button Elder Translator page was not visually reviewed in a browser in
this environment.
