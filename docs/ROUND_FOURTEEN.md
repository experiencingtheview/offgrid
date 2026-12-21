# Round fourteen follow-up tools

Round fourteen adds ten local-first tools. They stay free, MIT, offline, and
free of accounts, API keys, telemetry, and cloud calls. Every command accepts
`--workspace DIR` after its flags. State is stored in `.offgrid/round14/` with
private permissions. No tool sends data, publishes, deletes user files, or
adds prices or checkout.

Round twelve code was not present in this workspace, so these are new modules
and commands without changes to earlier round modules. The shared contact
points are `offgrid/cli.py`, `offgrid/safety_cards.py`, `README.md`,
`CHANGELOG.md`, `pyproject.toml`, and this file. Rebase and keep both sides if
another thread also edits them.

Seven new safety cards were added to `offgrid/safety_cards.py` (19 cards
total). Each has the hazard why, signs to recognize, safe steps, a **STOP AND
GET HELP** line, and official sources checked on 2026-12-21. OffGrid does not
fetch those pages at runtime. Check the current edition and local rules.

## 3. Vehicle Dwelling Stealth & Safety (priority)

```console
offgrid vehicle-dwelling assess --vehicle "Van" --cook-fuel propane \
  --windows-sealed --location-type street --local-rules-checked --co-alarm
offgrid vehicle-dwelling status
offgrid vehicle-dwelling checklist
```

- "Stealth" here means low-profile, lawful, leave-no-trace habits. The tool
  does not help anyone hide from police or property owners. It tells you to
  park only where stays are allowed, ask permission on private land, keep
  noise and light low, and leave no trash or waste.
- Red flags: engine running while you stay or sleep inside; a fuel-burning
  heater inside; fuel cooking in a sealed vehicle or with no open vent; fuel
  use with no working CO alarm.
- Amber flags: electric cooking or heating load; no CO alarm even with
  electric only; local rules not checked; unclear location type; sealed and
  vent-open marked together.
- Green means the recorded answers pass the basic checklist. Check conditions
  again on site.
- **Limit:** this is general safety and legal-awareness guidance, **not legal
  advice**. Local parking, occupancy, waste, and fire-ban rules differ and
  change. Check current rules with the land manager or local authority.
- State: `.offgrid/round14/vehicle_dwelling.json` (stores only the latest
  answers and findings, not an exact address). Safety cards: carbon monoxide,
  fuel storage, and vehicle dwelling.

## 6. Flood & Fire Evacuation Drills (priority)

```console
offgrid evac-drills templates
offgrid evac-drills script fire
offgrid evac-drills plan fire "Mailbox at the lane" --routes "Front door; back window"
offgrid evac-drills start fire
offgrid evac-drills step drill-1 alarm
offgrid evac-drills step drill-1 two-ways
# ...mark each remaining step...
offgrid evac-drills complete drill-1 --minutes 3 --notes "All out through front door"
offgrid evac-drills status
```

- Two templates: `fire` and `flood`. Steps are practice only. Never make real
  smoke, flame, or flood water for a drill.
- A drill starts open, marks each step by id, and completes only after every
  step is marked. You can enter measured minutes or use the start/end time.
- Fire is due again after 180 days; flood after 365 days. A plan is saved per
  kind with a meeting place, routes, and notes. A drill can run before a plan
  is saved, with a warning to add the plan.
- One open drill at a time. History is kept; old drills are not deleted.
- **Limit:** the tool does not call emergency services, send alerts, or know
  your local hazards. For a real fire, flood, or danger to life, call your
  local emergency number. Follow official local evacuation orders.
- State: `.offgrid/round14/evac_drills.json`. Safety cards: fire evacuation
  and flood.

## 1. Solar Cooking Planner

```console
offgrid solar-cooking --food poultry --cooker box --sun-hours 6 \
  --ambient-f 65 --wind low --load medium --measured-temp 170
```

- Safe minimum internal temperatures come from USDA FSIS: poultry 165 F
  (74 C), ground meat 160 F, whole cuts and fish 145 F with a 3 minute rest,
  leftovers and casseroles 165 F, egg dishes 160 F. Vegetables use 165 F as a
  conservative target and should be steaming and tender.
- A measured temperature decides doneness. Below the minimum gives
  `NOT_DONE`; at or above gives `SAFE_MINIMUM_REACHED`. Without a reading, the
  verdict is only a plan (`PLAN_OK_USE_THERMOMETER` or
  `NOT_ENOUGH_SUN_TODAY`).
- Time is a labelled planning estimate from base minutes and factors:
  cooker box 1.0 / panel 1.2 / parabolic 0.8; wind low 1.0 / medium 1.25 /
  high 1.6; load small 0.8 / medium 1.0 / large 1.4; ambient under 50 F x1.5
  and under 70 F x1.2; usable sun is 65% of forecast sun hours. These are
  assumptions, not tested cooker times.
- Food safety: keep perishable food at 40 F or below until cooking; keep hot
  food at 140 F or above; do not leave food in the 40 F to 140 F danger zone
  over 2 hours (1 hour above 90 F). Never partly cook and finish later. When
  in doubt, throw it out.
- **Limit:** the tool does not measure temperature, sun, or cooker
  performance, and it cannot promise food is safe. You need a food
  thermometer. Safety card: `solar_cooking`.

## 2. Community Mesh Health Map

```console
offgrid mesh-health-map enable --consent --grid-degrees 1.0
offgrid mesh-health-map record --lat 46.123 --lon -122.987 --signal good --battery 87 --recency under_1h
offgrid mesh-health-map bulletin
offgrid mesh-health-map map ~/Desktop/mesh-map.html
offgrid mesh-health-map receive neighbor-map.json
offgrid mesh-health-map disable
```

- Off by default. `enable` needs `--consent`. `disable` revokes consent and
  blocks recording, bulletins, receiving, and map export. Local blurred counts
  stay on the computer.
- **Blurred by design:** each reading is rounded at once to a coarse grid cell
  (0.25 to 5 degrees; default 1 degree). The tool stores only the cell id,
  signal count, coarse recency bucket, and 20% battery bucket. It never stores
  or sends exact coordinates, node names, node ids, device addresses, or
  timestamps.
- A bulletin contains cell counts only and marks `blurred: true` and
  `contains_exact_locations: false`. Received bulletins must have the same
  schema and grid, be marked blurred, contain no extra fields, and have counts
  that add up. A wrong grid is refused. Changing your grid clears old cells.
- `map` writes a self-contained offline HTML/SVG grid sketch to a new file
  only. It has no scripts, network requests, or basemap.
- **Limit:** OffGrid does not send or receive anything over the network. You
  share the bulletin or map file with your own mesh or file tool. Received
  data is treated as unconfirmed community reports.
- State: `.offgrid/round14/mesh_health_map.json`.

## 4. Heritage Seed Story Keeper

```console
offgrid seed-stories add "Cherokee Purple" "Tomato" --source "Friend" --year 1998 \
  --origin "East Tennessee" --keeper "Aunt May" --traits "Dusky fruit" \
  --story "She carried these seeds in a jar from the old garden."
offgrid seed-stories story cherokee-purple "The drought year" "Only one plant lived, and she saved its seed." --told-by "Aunt May" --on 2026-08-01
offgrid seed-stories note cherokee-purple 2026 "Heavy fruit set." --outcome "Saved seed from two fruit"
offgrid seed-stories show cherokee-purple
offgrid seed-stories card cherokee-purple
offgrid seed-stories export ~/Desktop/seed-cards.md
```

- Keeps seed name, crop, source, year, origin, keeper, traits, stories, and
  yearly grow notes. Duplicate names get distinct ids instead of overwriting.
- `card` prints a plain text card and `export` writes Markdown cards to a new
  file only. Nothing is shared or published automatically.
- **Limit:** the tool does not verify seed identity, purity, or legal status.
  Check current local seed-sharing rules and never share treated seed.
- State: `.offgrid/round14/seed_stories.json`.

## 5. Workshop Project Planner

```console
offgrid workshop-planner create "Garden shelf" --goal "Keep pots off the floor" --safety-card machinery
offgrid workshop-planner add-material project-1 "Shelf board" --quantity 2 --source scavenged
offgrid workshop-planner add-material project-1 "Bracket" --source new --why-new "No safe salvaged bracket fits."
offgrid workshop-planner add-step project-1 "Check the board for rot" --safety-card salvage
offgrid workshop-planner have project-1 mat-1
offgrid workshop-planner done project-1 step-1
offgrid workshop-planner plan project-1
```

- New materials default to `scavenged`. Sources are `scavenged`, `scrap`,
  `reused`, and `new`. A `new` part needs a short `--why-new` reason; without
  one it is refused to keep salvage first.
- `plan` orders materials salvage first (scavenged, scrap, reused, new), shows
  "have" and "need", lists new-part reasons, and includes salvage and project
  safety cards. It uses no prices.
- **Limit:** this is a materials and task plan, not structural, electrical,
  fuel, or code approval. A salvaged part that is cracked, bent, burned, or
  part of a safety-critical system needs a qualified check.
- State: `.offgrid/round14/workshop_projects.json`.

## 7. Community Radio Station Kit

```console
offgrid radio-station-kit plan "Ridge Radio" --country US --region "Example" --regulator FCC
offgrid radio-station-kit law-check --source "FCC LPFM" \
  --url "https://www.fcc.gov/media/radio/lpfm" --checked-on 2026-12-01 \
  --notes "Read the current LPFM page and licence limits." --confirmed-current
offgrid radio-station-kit licence licensed --reference "LPFM-123" --call-sign "KRID" --frequency 98.1 --power "100 W"
offgrid radio-station-kit status
```

- Saves station details, licence or permission status, call sign, frequency,
  power, and regulator. Status `licensed` or `unlicensed_allowed` needs a
  reference. OffGrid does not verify it with the regulator.
- A law check needs `--confirmed-current`, a single https link, a date not in
  the future, and notes on what you checked. `status` reports readiness only
  when the latest check is 180 days old or less AND the recorded licence
  status has a reference. It also lists missing items such as no regulator
  name.
- **Limit:** this is legal-awareness guidance, **not legal advice**. It does
  not grant a licence or decide whether you may transmit. Check current rules
  with your radio regulator before you build, buy, or transmit. Safety card:
  `radio_station`.
- State: `.offgrid/round14/radio_station_kit.json`.

## 8. Water Rights & Rules Explainer

```console
offgrid water-rules topics
offgrid water-rules explain rainwater_harvesting
offgrid water-rules plan --jurisdiction "Example County" --source-type rainwater_harvesting --use "Garden and toilet"
offgrid water-rules record-check --source "County water desk" \
  --url "https://example.gov/water" --checked-on 2026-12-01 \
  --notes "Called and read the current rainwater page." --confirmed-current --topic rainwater_harvesting
offgrid water-rules status
```

- Topics: rainwater harvesting, wells and groundwater, surface water, greywater
  and reuse, and storage tanks and hauling. Each explains the idea in plain
  words, what varies by place, questions to ask the water agency, and what not
  to assume.
- It teaches checking current law in six steps: name the place and source,
  find the official water agency or tribal authority, read the current page,
  record the date and link, ask your questions, and re-check before any change
  (and at least every 180 days).
- A recorded check needs the same confirmation, https link, past date, and
  notes. `status` reports "ready for next step" only when the latest check is
  180 days old or less. It never says a plan is legal or permitted.
- **Limit:** this is general information, **not legal advice**. It does not
  give a legal answer for any place and does not replace current law, your
  water agency, tribal authority, or a qualified local advisor. Safety card:
  `water_rules`.
- State: `.offgrid/round14/water_rules.json`.

## 9. Scavenger's First Aid for Machines

```console
offgrid machine-first-aid symptoms
offgrid machine-first-aid triage fuel_smell
offgrid machine-first-aid label "Generator" "Taped fuel hose" --hazards fuel,electrical \
  --date 2026-12-01 --review-on 2026-12-20 --performed-by "Sam" \
  --use-limit "Run only outdoors for one job; stop if the hose moves." --stop-condition "Stop for any fuel smell or leak."
offgrid machine-first-aid check
offgrid machine-first-aid labels
offgrid machine-first-aid retire repair-1 --note "Permanent hose fitted"
```

- `triage` gives `DO_NOT_USE` or `INSPECT_FIRST` with a plain reason, first
  action, next step, and safety card. It never says to bypass a guard, fuse,
  brake, or safety switch.
- `label` records a temporary repair and prints a clear risk label. Hazards:
  electrical, fuel, rotating, pressure, lifting, brake, structural, hot,
  sharp, none. Any of electrical, fuel, rotating, pressure, lifting, brake, or
  structural makes it HIGH risk; hot or sharp makes it MEDIUM; none makes it
  LOW. Every label says **TEMPORARY REPAIR**, gives the risk, date, review
  date, use limit, and stop line.
- Review date must be after the repair date and within 90 days. `check` marks
  labels ACTIVE_TEMPORARY, REVIEW_SOON (7 days or less), or
  EXPIRED_DO_NOT_USE (past review date). `retire` removes the label from the
  machine but keeps the history record; records are not deleted.
- **Limit:** a temporary repair is never a permanent fix. High-risk repairs
  need a qualified person before use. This is not a repair manual or a
  substitute for a technician. State:
  `.offgrid/round14/machine_first_aid.json`. Safety cards: machinery,
  electrical, fuel storage, falls.

## 10. Decade Archive

```console
offgrid decade-archive baseline ~/Photos --name "Family photos" --output ~/Backups/photos-manifest.json
offgrid decade-archive verify archive-1
offgrid decade-archive add-copy archive-1 --location "Off-site safe at sister's house" --media usb --verified-on 2026-12-03
offgrid decade-archive status
```

- `baseline` reads the folder only, hashes each regular file with SHA-256,
  and saves the manifest in local state. It skips symlinks and reports how
  many it skipped. Limit: 5,000 files and 2 GB per archive; split larger
  folders into parts. `--output` writes a manifest copy to a new file only.
- `verify` reads the folder again and reports unchanged, changed, missing,
  and new files. It exits with a failure code on changed or missing files.
  New files are listed but not treated as loss. Verification changes nothing.
- `add-copy` records a backup copy you made yourself (location, media, date)
  and tracks copy count and media kinds. `status` shows preservation steps and
  a yearly checksum reminder.
- Preservation steps: keep at least three copies in total, use at least two
  kinds of media, keep one copy off site, keep a manifest copy with backups,
  check checksums yearly, move to current media about every five years, and
  write a plain README. Sources: Library of Congress Personal Digital
  Archiving and Preservation FAQ, checked on 2026-12-21.
- **Limit:** OffGrid does not copy, upload, delete, or encrypt files. It makes
  checksums and local manifests only. You make the copies with your own file
  tool and keep them safe. State:
  `.offgrid/round14/decade_archive.json`.

## Shared behavior and limits

- No round twelve modules were present in this workspace. Nothing here
  duplicates round six's salvage route planner, doctor bag, neighborhood
  watch, blackout radio, or water harvest optimizer: this round adds vehicle
  dwelling safety, evacuation drills, solar food safety, blurred mesh coverage,
  seed stories, workshop projects, radio legal checks, water rules learning,
  machine temp-repair labels, and archive checksums.
- All ten tools keep state local under `.offgrid/round14/` with private file
  permissions on POSIX. Local state is not encrypted by these modules; use
  OffGrid command backup for an encrypted backup if needed.
- OffGrid makes no network request for any round fourteen command.
- Seven new safety cards cover solar cooking, vehicle dwelling, fire
  evacuation, flood, community radio, water rules, and machinery. They are
  general guidance, not legal, medical, or engineering advice.
