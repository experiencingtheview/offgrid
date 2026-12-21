# Round Fifteen: Phone Hub Follow-Ups

Round fifteen adds five phone-hub tools in build order 2, 10, 9, 3, 1. They
build on existing modules instead of repeating earlier rounds. Everything is
local, free, and offline: no account, API key, telemetry, cloud, or phone
password storage. OffGrid does not configure a phone hotspot, run a phone NPU,
control a charger, switch Zigbee, or control cameras, lights, locks, or
vehicles.

## Phone hub architecture

The phone is the local hub. Its camera and AI recognition chip (NPU) are the
vision and brain node. The phone sits on a dock, its battery acts as a UPS,
and it uses an OffGrid-owned local Wi-Fi network with a password set in the
phone settings. Meshtastic can add long-range messages. The phone NPU runs in
short bursts with rest time to control heat. A charge-limit and battery-health
watch gives advice only.

`offgrid phone-hub` records this plan and the real test results:

- `configure "PHONE MODEL" --own-wifi-ssid "NAME" --wifi-secured --docked`
  saves the model, local Wi-Fi name, charge limit, and optional Meshtastic
  long-range choice. It refuses to continue unless you confirm the Wi-Fi has a
  password. It never stores the password.
- `record-test "PHONE MODEL" --tests local_wifi,camera_npu,docked_power,battery_ups,meshtastic,heat_soak --passed|--failed`
  records a real test for that exact phone model. Hub mode is ready only when
  the latest test on the exact model passed and lists every required check.
- `npu-schedule --work 20 --rest 60 --max-temp 40` sets a heat plan. Duty
  cycle must be 50% or less. `npu-read TEMP_C [--ran N]` says `RUN`, `REST`,
  or `COOL_DOWN`. `--ran` is how many seconds the last burst actually ran
  (default 0), so a safe temperature with a short or no burst reports `RUN`,
  while a full burst reports `REST`.
- `battery-watch --charge 80 --health 92 --temp 32 [--power-out] [--drain N]`
  gives read-only advice for charge limit, health, temperature, and UPS
  runtime. It does not stop charging.
- `zigbee` and `gate zigbee` always show Zigbee-from-phone as gated and
  unavailable. There is no Zigbee control path in this build.
- `gate camera|vision|npu|meshtastic|zigbee|voice|battery [--simulation]`
  shows the gate. Camera-based real use needs hub mode ready. An explicit
  simulation flag is allowed and marked simulated everywhere.

Real test result records are required. OffGrid does not pretend a test ran.
When hub mode is blocked, the camera-based features either refuse real use or
run only in clearly marked simulation.

## 2. Talk to Your House (`offgrid house-narrator`)

- Collects real status from the existing health dashboard, phone hub, machine
  first-aid labels, evacuation drills, rig watcher, and decade archive.
- Sorts stop-now items first, then soon items, then routine items.
- If a local source cannot be read, it adds an "unknown" item instead of
  treating the source as all-clear.
- Warns when a rig watcher active stage is blocked by an expired law check.
- Keeps the latest 20 short narration summaries locally; older summaries roll
  off. It never deletes source records from other tools.
- Builds short plain speech text, for example: "OffGrid house status.
  Something needs action now. First: House battery. House battery voltage is
  too low."
- `--speak` uses the existing local voice engine. If no local voice is
  installed, it says so and leaves the text on screen. It never claims speech
  happened.
- `--no-health` skips the health dashboard. `--max-items 1..6` controls how
  many items are read. Stop-now items still come first.
- It is general guidance, not legal, medical, or emergency advice.

## 10. Unboxing (`offgrid unboxing`)

Ten guided steps, about ten minutes total:

1. Box check (60 s)
2. Dock the phone and power it on (60 s)
3. Make your own local Wi-Fi (60 s)
4. Pair by QR code (90 s)
5. Hear your voice guide (60 s)
6. Set the AI chip heat plan (60 s)
7. Check the battery as a UPS (60 s)
8. Test hub mode on this exact phone model (90 s)
9. Optional Meshtastic long range (30 s)
10. Zigbee stays gated for now (30 s)

The time is a guide, not a hard limit. The status shows elapsed and remaining
time and notes when you are over the guide time. Safety stops come before
finishing quickly.

- `start` opens one guide session. Steps must be completed in order.
- `step STEP_ID` waits for the matching real record: local Wi-Fi needs a
  configured secured SSID, QR needs a generated local QR, voice needs the
  intro, NPU heat needs a schedule, battery UPS needs a reading, and the model
  test needs a recorded test for this phone model. A failed test still closes
  the step with a warning, and hub mode stays blocked.
- `qr [--pair-url URL] [--base-url URL] [--output FILE.svg]` uses the existing
  `phone.qr_svg` code. It accepts only local addresses (private IP, localhost,
  or `.local`). Public links are refused. It never overwrites a file and does
  not start a server. OffGrid does not store a one-time code.
- `intro [--speak]` prints the voice intro script and uses the local voice
  engine only when asked and available.

## 9. Apprentice in Your Pocket (`offgrid pocket-apprentice`)

A camera and voice repair coach with honesty and safety gates. It uses the
existing machine-first-aid triage and safety cards. It is not a learning
course and not a certified diagnosis.

- Real camera use needs hub mode ready; `--simulation` runs the workflow
  marked simulated.
- `start SYMPTOM --machine "NAME"` shows the triage decision, stop line, and
  safety gates. `acknowledge` is required before photo labels or checks.
- `photo FILE --labels loose_part,damaged_cord` accepts only local PNG or JPEG
  files up to 5 MB. It saves the file hash, format, size, and your labels only.
  It does not store or upload the photo and does not recognize objects.
- Face, person, plate, audio, and biometric labels are refused.
- `check FINDING yes|no` runs guided confirmation. Confidence caps are 85%
  real, 55% simulation, 30% for an unknown finding, and 50% with no labels.
  The ladder never goes backward: one agreeing check gives 50% real (40%
  simulation), two gives 75% real (50% simulation), and three or more reaches
  the cap (85% real, 55% simulation). Disagreeing checks reset stability and
  confidence to zero.
- A finding needs at least two agreeing checks for 75% confidence or three for
  the full cap. `confirm FINDING` fails until confirmed. A confirmed finding
  gives safe repair steps and keeps the triage decision, including DO NOT USE
  for hazards such as a damaged cord, fuel leak, or missing guard.
- Never bypass guards, fuses, brakes, or safety switches.

## 3. Salvage Scanner (`offgrid salvage-scanner`)

- `assess ITEM CONDITION resell|reuse|parts|scrap|skip --labels metal_part,battery`
  saves AR-style text labels with capped confidence. Real labels need hub mode
  ready; `--simulation` is marked simulated. Unknown labels are capped at 30%.
  It does not identify objects by itself.
- Each assessment includes guided confirmation tests. A battery label adds a
  check for swelling, splits, heat, and no puncture or short.
- `price-add ITEM LOW HIGH --source-url https://... --checked-on YYYY-MM-DD`
  records a dated price range from an https source. HTTP links, future dates,
  negative numbers, and high below low are refused. Prices older than 365 days
  become stale and are not used.
- `prices [ITEM]` lists current and stale saved ranges. `price-range ITEM`
  combines only current saved ranges and shows their source links and dates.
  If there is no current sourced range, it refuses instead of inventing one.
  This is not an appraisal or an offer.
- `plan ITEM CONDITION PASS ...` saves an assessment, looks up a sourced price
  range for non-skip decisions, and adds the find to the existing scavenger
  route salvage passport. `skip` needs no price.
- No live prices, listings, uploads, sales, or deletions happen.

## 1. Rig That Watches Itself (`offgrid rig-watcher`)

Stages, in order:

1. `observe` - log events only. No alert, light, or track.
2. `alerts_light` - camera/light/alert first version. Two cameras must confirm
   a person inside the geofence within 5 seconds. The result is a local in-app
   alert record plus a planned light turn-on.
3. `light_track` - available only after the previous stage has recorded at
   least one confirmed alert. Adds a geofence-limited light and track plan.

Rules:

- Active stages need a geofence, explicit revocable consent, and a current law
  check: https source, confirmed check, 180 days or newer. `law-check` refuses
  HTTP, unconfirmed checks, and future dates. `revoke` returns to observe.
- Stage three stays real-gated. Simulated history never unlocks real
  `light_track`; a simulated stage-three run needs `--simulation`, and real
  events remain blocked until a real, non-simulated `alerts_light` record
  exists inside the retention window.
- Events outside the geofence are ignored for alerts, lights, and tracking.
  Events with no position are logged but cannot trigger action.
- Two different camera IDs must see a person inside the geofence within 5
  seconds. Both events must still be inside the current geofence and from the
  current camera list, so changing the geofence cannot reuse an old waiting
  event. A pair is consumed, so one sighting cannot alert twice. Non-person
  events are logged only.
- Faces, plate numbers, audio, weapons, locks, and vehicle control are refused
  or absent. No video, image, or audio is stored. Only local event metadata is
  kept. The retention limit (30 days by default) is enforced in reports and
  confirmation: older events are marked `expired`, counted as expired, and
  excluded from history and pairing. They are not used for active actions.
  OffGrid does not silently delete local state files.
- OffGrid controls no hardware. The output says `hardware_controlled: false`.
  Planned actions are data with `executed: false`. Alerts are recorded locally
  through existing alert routing in-app state; OffGrid sends no message by
  itself.
- Real events need hub mode ready; `--simulation` is marked simulated.
- A confirmed alert records one local in-app alert (`rig-watch-rig-event-N`).
  The safety card explains privacy and legal awareness. This is not legal
  advice. Local rules vary.

## Safety card

Round fifteen adds `rig_watch` ("Rig cameras, lights, and alerts"), bringing
the total to 20 cards. Sources checked on 2026-12-21:

- U.S. Federal Trade Commission, "How To Secure Your Home Security Cameras":
  https://consumer.ftc.gov/articles/how-secure-your-home-security-cameras
- UK Government / Information Commissioner's Office, "Guidance on the use of
  domestic CCTV":
  https://www.gov.uk/government/publications/guidance-on-the-use-of-domestic-cctv/domestic-cctv-using-cctv-systems-on-your-property

The card explains why cameras and automatic lights matter, signs to recognize,
safe steps, a stop line, and the checked sources.

## Integration and limits

- Reuses existing modules: `health_dashboard`, `machine_first_aid`,
  `evac_drills`, `decade_archive`, `scavenger_route`, `alert_routing`,
  `safety_cards`, `phone.qr_svg`, and `voice.speak`.
- No learning content (thread C) and no test infrastructure, FleetServer, voice
  bridge, Termux hub, or Glimmer changes (thread B).
- No phone hotspot setup, Wi-Fi password storage, NPU control, charger control,
  Zigbee enabling, camera/light/alarm/lock control, live price lookup, or sale
  listing is added.
- Real phone NPU recognition is not run by this Python build. Labels come from
  you or from the phone hub; this build checks confidence caps, gates, and
  honesty.
- State stays in `.offgrid/round15` with private permissions and local copies
  of the existing alert and passport stores.
- Tests live in `tests/test_round15_phone_hub_narrator.py`,
  `tests/test_round15_unboxing.py`, `tests/test_round15_salvage_scanner.py`,
  `tests/test_round15_salvage_and_rig.py`, and `tests/test_round15_cli.py`.
