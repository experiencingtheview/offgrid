# Changelog

All notable changes to OffGrid are recorded here.

## [Unreleased]

### Added

- Agent mailbox round adds a Tinstring-style offline mailbox for local agents under `.offgrid/mailbox/`, with no cloud, account, API key, telemetry or hidden network call. Owner grants are explicit, revocable and off by default; `offgrid mailbox grant` needs `--consent`, named agents, channels and scopes, and `grant-revoke` refuses new sends, blocks queued outgoing mail and refuses later receipt while keeping delivered mail. `offgrid mailbox send` delivers same-node agents straight to the local inbox and stores mail in a local outbox when the LAN or Meshtastic spool transport is offline; `--lan-path` and `--meshtastic-path` let two CLI nodes share a spool, and `flush`/`receive` deliver later with duplicate protection. A revoked send grant blocks only mail with no remaining active send grant, while each node keeps its own explicit receive grant. Tier hand-up and hand-down are local metadata handoffs between phone, hub and server tiers with a handoff trail. Every state-changing action and recorded refusal writes a hash-chained entry to `.offgrid/mailbox/audit.jsonl`, checked by `audit-verify`; tests cover grant revocation, offline delivery and audit completeness. See [docs/AGENT_MAILBOX.md](docs/AGENT_MAILBOX.md).
- Boot-into-OffGrid kiosk mode adds a phone tier and a home hub tier under `.offgrid/kiosk/`, with no account, API key, telemetry, cloud call, upload, price, checkout, hardware control claim or silent delete. On a DOOGEE/Termux phone (no root, wipe or bootloader unlock), OffGrid starts on boot, opens the Command Center full screen, restarts after a crash or hang, and exits only via an owner PIN or gesture with lockout. Meshtastic, MeshCore and ATAK are required in the kiosk allowlist, and phone UI escape paths such as Settings, launchers, browsers, phone/file apps, Termux, System UI and the store are refused. Status reports the phone as not locked down yet until the owner completes the Android lock-task and home-app steps and records them with `confirm-lockdown`; the kiosk page has an Owner exit control that checks the PIN or gesture through the local `/api/kiosk/exit` endpoint with the same lockout, and supervisor exit and uninstall stop both the supervisor and the Command Center. The 24/7 charging and heat guardrails give charge-limit guidance, throttle heavy work at 40 C, pause at 45 C and resume at 38 C, keep a bounded thermal report and pause the running phone kiosk with resume hysteresis. The home hub tier writes an autostart system service for the Command Center, runs a watchdog for crash and hang recovery, boots straight to the Command Center with no desktop, gives plain-language failure status, measures cold-boot timing from system uptime when available, and rolls back to the last-known-good config saved at a healthy start after a bad start or power loss. Guided first-boot setup walks a beginner through each step, and experienced users can skip ahead with short, direct steps. Reversible uninstall removes only the OffGrid boot hook and keeps chats, models, keys and backups. See [docs/KIOSK_MODE.md](docs/KIOSK_MODE.md).
- Round four local-first tools add ten free, offline tools under `.offgrid/round4/` with no accounts, API keys, telemetry, cloud calls, uploads, prices, payments, checkout, hardware control, or deletions. Salvage Safety Passport (`offgrid salvage-passport`) records salvaged item source, hazards, and checks, requires a qualified safety check for high-risk hazards, and refuses READY on unknown hazards or failed checks. Second-Life Battery Grader (`offgrid second-life-battery`) grades from rated and measured Ah, condition, and resting voltage with RETIRE below 60% and DO_NOT_USE for swollen, leaking, damaged, or very low resting voltage. Rig Clearance Scout (`offgrid rig-clearance`) compares recorded rig size and weight with limits you enter and a safety margin, with no sensors, GPS, live maps, or vehicle control. Caregiver Check-In (`offgrid caregiver-checkin`) requires explicit consent, stores a local check-in plan and log, supports revoke with hidden details and kept records, and sends nothing. Solar Load-Shedder (`offgrid solar-shed`) computes a plan-only load shed order from user-entered watts, hours, battery, and solar numbers and never schedules critical loads to shed. Water Quality Log (`offgrid water-quality-log`) stores local pH, turbidity, free chlorine, and bacteria readings with review flags and STOP for bacteria present; it never certifies water as safe. Pantry Rotation Brain (`offgrid pantry-brain`) gives a use-first rotation plan with best-by urgency, low-stock targets, and 1 gallon per person or pet per day water math in a separate store from `pantry-rotation`. Fire-Ready Checklist (`offgrid fire-ready`) tracks smoke alarms, CO alarm, extinguisher, two ways out, meeting place, and drills with due dates and never tests equipment or fights fires. Quiet Guardian (`offgrid quiet-guardian`) requires explicit consent for quiet-hours noise notes with no audio recording, offers calm scripts and an escalation ladder, and hides details on revoke while keeping records. Barter Board (`offgrid barter-board`) requires explicit consent for local offers and wants with no prices, payments, uploads, or messages, shared-word matching only, and closed listings kept. All ten reuse the existing 39-card safety set (39 total), print a STOP AND GET HELP stop-line, keep corrupt state unchanged, and never delete records silently. See [docs/ROUND_FOUR.md](docs/ROUND_FOUR.md).
- Round sixteen follow-ups add five local-first household and vehicle safety tools with no accounts, API keys, telemetry, cloud, uploads, prices, checkout, hardware control, or deletions. Household Shutoff Map (`offgrid shutoff-map`) stores gas, electric, and water main shutoff locations and breaker/valve labels locally and writes a printable emergency card that never overwrites a file; it turns off no utility and says to leave first for a gas smell, call from a safe place, and let a qualified professional turn gas back on. Household Emergency Communication and Reunification Plan (`offgrid family-plan`) requires explicit consent, stores household contacts, an out-of-area contact, near-home and outside-neighborhood meeting places, and a check-in plan, revokes access to viewing and printing while keeping saved records, and sends nothing. Towing and Payload Margin Planner (`offgrid tow-plan`) checks GVWR, curb weight, payload, GCWR, trailer GVWR, tow rating, tongue rating, and the common 10-15% tongue-weight range from numbers you enter; it makes no scale measurement, gives no legal advice, and controls no vehicle. Wood Heat and Chimney Safety Planner (`offgrid wood-heat`) records appliance, chimney, clearance, alarm, annual sweep, and dry-wood moisture details with READY/CAUTION/NOT_READY status at or below 20% wood moisture and never inspects a chimney or controls heating equipment. Deep Pantry Rotation (`offgrid pantry-rotation`) keeps local shelf-stable food and water records with best-by dates, oldest-first rotation order, low-stock targets, and 1 gallon per person and pet per day water math; it estimates no calories, uses no prices, keeps zero-quantity records, and deletes nothing. Five safety cards were added (`shutoffs`, `family_plan`, `towing`, `wood_heat`, `pantry`; 39 total) with official https sources checked on 2026-12-23. See [docs/ROUND_SIXTEEN.md](docs/ROUND_SIXTEEN.md).
- Wow Tier 2 part 1 adds five local-first tools that build on the phone-hub architecture with no accounts, API keys, telemetry, cloud, uploads, prices, checkout, hardware control, or deletions. Clone of the User (`offgrid user-clone`) answers any person's questions only from that person's own saved recordings with a `[rec-N]` citation for each quote, labels every answer as an AI clone, requires explicit consent, and refuses new recordings and answers after revocation while keeping saved records. Predict the Breakdown (`offgrid predict-breakdown`) gives a rule-based equipment risk score and LOW/MEDIUM/HIGH window from typed age, service, repair, symptom, and runtime records; it reads no sensors and is not a certified prediction. Drone Delivery (`offgrid drone-delivery`) plans pad-to-pad first, with stage two gated on a passed stage-one empty flight and a current 180-day https rules check; it refuses overflight of people, beyond-visual-line-of-sight, and night without lights, and it does not fly or request airspace authorization. Camp Packs Itself (`offgrid camp-pack`) is a local packing sequencer with verification and interlocks (stove needs fuel and lighter, filters need water, CO alarm and headlamps need batteries) and packs no items. Rig Spotter (`offgrid rig-spotter`) gives guidance-first spotting steps, a low-clearance check with a one-foot margin, and get-out-and-look steps when no spotter is present; it makes no autonomous driving claim and controls no vehicle. Three safety cards were added (`user_clone`, `drone_delivery`, `rig_spotter`; part of the 39-card set) with official https sources checked on 2026-12-21. See [docs/WOW_TIER_TWO.md](docs/WOW_TIER_TWO.md).
- Round twelve follow-ups add ten local-first tools in build order 4, 7, 10 first. Elder Fall Watch (`offgrid elder-fall-watch`) is privacy-first with explicit consent, non-camera sensors only, refused cameras and microphones everywhere including private spaces, local check-ins, one local alert per missed check-in, and safe fall response steps; a missed check-in is unknown, never fine. Microgrid Fairness Engine (`offgrid microgrid-fairness`) records shared solar production, grid import and export, and per-member metered use, splits the pool by equal, shares, usage, or contribution weights with caps at actual use and fair redistribution of unused share, and is local energy allocation only with no payments, hardware control, or legal or utility advice. Annual System Audit (`offgrid annual-audit`) runs a yearly ten-check local list for backups, batteries, sensors, skills, and legacy with a 365-day due date and an overdue flag; it tests no hardware and deletes nothing. Dust Storm Guardian (`offgrid dust-storm`) records local visibility, wind, and PM2.5 readings against custom limits, marks stale readings over 180 minutes as unknown, records one local alert per reading and level, and gives home sealing and NWS vehicle steps; it is not an official dust storm warning. Community Seed Vault (`offgrid seed-vault`) stores local seed lots, germination tests, low-viability and retest flags, marks treated seed never shareable, and gates shared withdrawals on a current 365-day https local-rules check. Roof Rainwater Quality Tester (`offgrid rainwater-quality`) screens entered test results and roof details with clear verdicts, always marks water as not certified potable, gives no treatment doses, and asks for local health department advice. Workshop Dust & Fume Guard (`offgrid workshop-air`) screens ventilation and PPE, refuses mixing cleaners and enclosed fume work, puts local exhaust first, and rejects dust masks for fumes. Fishing & Foraging Log (`offgrid fishing-foraging`) requires a current dated https local-rules check per place, refuses kept foraging without a confident ID, and reminds you to check advisories. Vehicle Escape & Recovery Coach (`offgrid vehicle-escape`) gives safe jacking and winch steps behind a safety gate: never under a vehicle held only by a jack, rated points only, dampener and clear zone for winching, and an emergency get-out for moving water. Story-to-Lesson Converter (`offgrid story-lesson`) builds local lesson drafts only from the story's own sentences, matches hazard words to safety cards, blocks export until a named reviewer confirms the safety review, and never overwrites. Seven safety cards were added (`dust_storm`, `elder_fall`, `workshop_air`, `vehicle_recovery`, `seed_vault`, `foraging`, `annual_audit`; part of the 39-card set) with official sources checked on 2026-12-21. Plan limits: OffGrid controls no hardware, fetches no weather or official warnings, uploads nothing, and gives no certified electrical, medical, legal, food-safety, plant-health, or recovery authority. See [docs/ROUND_TWELVE.md](docs/ROUND_TWELVE.md).
- Round ten follow-ups add ten local-first tools in build order 4, 5, 9 first. River & Arroyo Watch (`offgrid river-watch`) records local water readings, computes rise rate, marks stale readings over 120 minutes as unknown (never safe), records one local alert per reading and level on warning or danger through existing alert routing, and links to the existing flood drill and flood safety card; it is not an official flood warning and does not fetch weather or gauges. Fermentation & Preservation Coach (`offgrid fermentation-coach`) refuses oven, open-kettle, microwave, dishwasher, sun, and low-acid water-bath canning, gives tested-recipe gates for safe methods, invents no processing times or recipes, and logs a batch only with a current (365-day) https recipe source from a .gov, NCHFP, or .edu host. Elder Tech Translator (`offgrid elder-translator`) gives plain-language answers from a fixed 21-term local glossary with no AI or network, optional local voice that honestly reports a missing engine, scam/password warnings, and a self-contained offline big-button high-contrast HTML page that refuses to overwrite. Solar Panel Doctor (`offgrid solar-panel-doctor`) gives safe likely causes from readings you enter behind a safe-measurement gate and is not a certified electrical test. Insect & Pest ID + Response (`offgrid pest-response`) gives a capped-confidence trait shortlist, refuses certainty, stores no photos, and gives safe response steps with emergency and tick-clinician gates. Community Tool Library Heavy Edition (`offgrid tool-library`) requires a local skill sign-off, safety-card acknowledgement, and current expiry before heavy-tool checkout, and tracks loans, returns, damage, and repairs; sign-offs are not licences. Vehicle Winterization / Desertization (`offgrid vehicle-seasons`) gives conditional winter and desert checklists with the existing vehicle-dwelling and carbon-monoxide safety cards. Memory Lane Mapper (`offgrid memory-lane`) keeps private places and stories local and exports a new Markdown book with coordinates left out by default. Scavenged Solar Array Builder (`offgrid solar-array-builder`) sorts panels and groups them only when every pair has Vmp and Imp within 5%, uses a separate controller per group, estimates cold Voc as Voc x 1.25 and cold current as Isc x 1.25, uses parallel strings only when `--max-amps` is set and every panel has Isc, keeps string lengths equal, and leaves leftover panels unused. OffGrid Census (`offgrid offgrid-census`) is anonymous, explicit opt-in, revocable, local-only, uses fixed coarse choices only with no free text or exact location, sends nothing, keeps a withdrawn response excluded until new choices replace it, and exports only a local aggregate without overwriting. Elder Tech Translator safety answers use the registered `elder_tech` card with FTC and CISA sources and word-boundary matching. Four safety cards were added (`solar_panel`, `pest_response`, `preservation`, `elder_tech`; part of the 39-card set) with official sources checked on 2026-12-21. Plan limits: OffGrid controls no hardware, fetches no weather or official warnings, uploads nothing, and gives no certified electrical, medical, legal, or food-safety authority. See [docs/ROUND_TEN.md](docs/ROUND_TEN.md).
- Round fifteen phone-hub follow-ups add five local-first tools in build order 2, 10, 9, 3, 1. Talk to Your House (`offgrid house-narrator`) reads existing health, phone-hub, machine-label, drill, rig, and archive status, puts stop-now items first, builds short plain speech, and uses the local voice engine only when asked and available. Unboxing (`offgrid unboxing`) gives ten guided steps over about ten minutes with local-only QR pairing, a voice intro, NPU heat plan, battery UPS check, per-model hub test, optional Meshtastic, and the Zigbee gate; steps wait for matching real records. Apprentice in Your Pocket (`offgrid pocket-apprentice`) is a camera and voice repair coach using existing machine-first-aid triage and safety cards, with safety acknowledgement gates, photo hash and supplied labels only, refused face/plate/audio/biometric labels, confidence capped below certainty, and repeated agreeing guided checks before confirmation. Salvage Scanner (`offgrid salvage-scanner`) gives AR-style text labels with capped confidence, guided confirmation tests, sourced and dated https price ranges that go stale after 365 days, no invented prices, and salvage passport integration. Rig That Watches Itself (`offgrid rig-watcher`) has staged autonomy: observe only, then camera/light/alert with two-camera person confirmation inside a geofence within 5 seconds, then a geofence-limited light and track plan after real (non-simulated) stage-two history; active stages need explicit revocable consent and a current confirmed law check (https, 180 days), outside-geofence events are ignored, a changed geofence cannot reuse an old waiting event, events expire by retention, and no hardware is controlled. Phone Hub (`offgrid phone-hub`) records local Wi-Fi, NPU duty-cycle heat control, charge-limit/battery-health UPS advice, per-model required tests, and a permanently gated Zigbee path; it never stores Wi-Fi passwords and does not control the hotspot, NPU, charger, or Zigbee. One safety card was added (`rig_watch`, part of the 39-card set) with official sources checked on 2026-12-21. All tools are local: no accounts, API keys, telemetry, cloud, uploads, or deletions. Plan limits: OffGrid does not run the phone NPU itself and labels come from you or the phone hub; no learning content or test/fleet/voice-bridge/Termux/Glimmer changes were made. See [docs/ROUND_FIFTEEN.md](docs/ROUND_FIFTEEN.md).
- Round fourteen follow-up tools add ten local-first product features. Vehicle Dwelling Stealth & Safety (`offgrid vehicle-dwelling`) checks fuel appliances, ventilation, carbon monoxide alarms, engine idling, and local-rule awareness with RED/AMBER/GREEN findings; "stealth" means lawful low-profile habits, not hiding from police, and the tool is not legal advice. Flood & Fire Evacuation Drills (`offgrid evac-drills`) give practice scripts, local plans, step-by-step drills, history, and 180/365-day due reminders. Solar Cooking Planner (`offgrid solar-cooking`) uses USDA safe minimum internal temperatures, the 40 F to 140 F danger zone, a food thermometer verdict, and labelled planning factors; it never promises food is safe. Community Mesh Health Map (`offgrid mesh-health-map`) is opt-in with explicit consent, rounds readings to coarse grid cells at once, stores only cell/signal/recency/battery-bucket counts, never exact coordinates or node ids, refuses unblurred or mismatched received maps, and writes an offline blurred HTML/SVG sketch to a new file. Heritage Seed Story Keeper (`offgrid seed-stories`) saves provenance, stories, and grow notes and exports local Markdown cards without automatic sharing. Workshop Project Planner (`offgrid workshop-planner`) defaults materials to salvaged/scrap/reused, requires a reason for new parts, orders salvage first, includes safety cards, and uses no prices. Community Radio Station Kit (`offgrid radio-station-kit`) saves a station plan, recorded licence status (not verified by OffGrid), and a confirmed, dated, https law check current within 180 days; readiness is based on your records and is not legal advice. Water Rights & Rules Explainer (`offgrid water-rules`) explains five topics, asks agency questions, teaches six steps for checking current law, and tracks a dated official check; it gives no legal answer for any place. Scavenger's First Aid for Machines (`offgrid machine-first-aid`) gives DO_NOT_USE/INSPECT_FIRST triage and high/medium/low temporary-repair labels with review dates within 90 days, expiry checks, and kept history. Decade Archive (`offgrid decade-archive`) makes read-only SHA-256 baselines and manifest copies to new files, verifies unchanged/changed/missing/new files, tracks backup copies you made, and shows preservation steps; it does not copy, upload, delete, or encrypt files. Seven safety cards were added (part of the 39-card set) with official sources checked on 2026-12-21. Plan limits: all tools are local and none send data or grant legal permission. See [docs/ROUND_FOURTEEN.md](docs/ROUND_FOURTEEN.md).
- Round six follow-up tools add ten local-first product features. Kit Graduation Day (`offgrid kit-graduation`) runs a real security report, first salvage passport entry, and backup restore drill, graduating only when all three pass. Scavenger's Route Planner (`offgrid scavenger-route`) stores rules-confirmed legal salvage sources, shows seasonal finds, plans a nearest-stop route with a no-price fuel estimate, writes an offline schematic map that is not for navigation, and keeps a salvage passport. Rig Health Twin (`offgrid rig-twin`) tracks parts, source (new, refurbished, scavenged, unknown), age, and service history with source-aware planning estimates and RED/AMBER/GREEN next steps. Doctor's Bag (`offgrid doctor-bag`) builds a verified read-only USB diagnostic folder and helper; it does not supply an operating system image. Neighborhood Watch (`offgrid neighborhood-watch`) is opt-in with explicit consent and shares only alert counts in coarse buckets; camera, image, video, audio, feed, face, and plate fields are refused. Fuel & Propane Prophet (`offgrid fuel-prophet`) learns burn rate from readings, detects refills, and forecasts run-out and town-run timing without fuel prices. Apprentice Exchange (`offgrid apprentice-exchange`) adds consensual learner-mentor pairing by mesh invite, Learning Center topic references for lesson plans, two-person safety sign-offs tied to safety cards, revocable pairings, and swap credit. Blackout Radio Hour (`offgrid blackout-radio`) builds bounded, expiring outage bulletins for roads, water, help needed, and morale with a next schedule time; the user sends the payload. Water Harvesting Optimizer (`offgrid water-harvest`) shows roof, rainfall, first-flush, filter, tank, and barrel math with labelled assumptions and an untreated-water warning. Legacy Mode (`offgrid legacy`) stores owner-confirmed, revocable incapacity, data inheritance, system transfer, and stories notes; it never stores passphrases, never publishes, is not encrypted by itself, and is not a legal will or medical order. A shared `offgrid safety-card` command gives hazard why, recognition signs, safe steps, a stop-and-get-help line, and official sources checked on 2026-12-21. Plan limits: mesh invites and bulletins are built locally and not sent automatically; map sketches are not navigation. See [docs/ROUND_SIX.md](docs/ROUND_SIX.md).
- Round three follow-up tools add a low-bandwidth update manager (`offgrid update check|download|apply|rollback`) with size shown at check time, signature checks, an explicit download command, rollback, and an offline status (the release manager runs when no pack path is given, including `offgrid update check` and `download`, or `apply` and `rollback` with `--install-dir`; `offgrid update ... PACK` checks, applies, or rolls back a signed update pack); a one-screen health check (`offgrid health --auto-hub` or `--hub-url URL`) with GREEN/YELLOW/RED and plain next steps (plain `offgrid health` runs the newer 0-100 health score); and a "Why did it do that?" explainer (`offgrid explain`) plus expandable explanations on every RV Hub alert. Guided sensor wiring (`offgrid sensor-wiring`) gives steps, diagrams, stop-and-get-help lines, and a reading check against the labelled batch-one simulator. Offline map packs (`offgrid map-pack list|fetch|verify`) verify hashes and optional Ed25519 signatures, show coverage and storage, and keep no download history. Household alert routing (`offgrid alerts`) builds and records a local, plan-only delivery plan for in-app, Meshtastic, and local-network channels, with quiet hours, escalation, and a plain summary; it does not send messages itself, and safety and critical alerts are never held back by quiet hours. `offgrid export` writes sensor history, notes, progress, and non-secret settings as CSV, JSON, and Markdown with a plain README and manifest. An accessibility pass adds RV Hub large text and high contrast buttons, visible keyboard focus, a plain status summary, and an audit plus honest not-verified list (`offgrid accessibility`). Local-network hub sync (`offgrid hub-sync`) pairs two hubs with a random local short code, local approval on the serving hub, rate limits, TLS, a pinned certificate, unpair and revoke commands, no shared local file paths, and a plain shared/not-shared list. Seasonal maintenance reminders (`offgrid maintenance status|done|snooze|history`) keep local checklists with gentle reminders and completion history. Plan limits: hub sync and map packs are command-line tools; the RV Hub web screen does not yet show sync pairing or a map tile viewer, and browser keyboard and screen-reader runs are not verified here. See [docs/ROUND_THREE.md](docs/ROUND_THREE.md).
- Round-eleven priority-five field follow-ups add ten local, offline tools with no accounts, API keys, telemetry, cloud calls, uploads, prices, checkout, hardware control or deletions: `offgrid ice-load` (owner water-equivalent snow load estimate using NWS guidance, optional owner roof limit and roof/ice stop lines); `offgrid laundry` (consent-based shared machine slots, overlap checks, hygiene and bleach safety, separate from the food commons); `offgrid road-report` (owner road and trail reports with confidence, observed, sent and received times, stale flags, consent-based paired convoy mesh sharing with encrypted envelopes and unverified report limits); `offgrid heritage` (text-only elder demonstration archive with explicit revocable consent and hidden, not deleted, withdrawn records); `offgrid battery-watch` (owner thermal readings, optional owner limit, hot, smoking, hissing, swelling or odor stop lines, and alerts that stay active until `acknowledge`); `offgrid tank-coach` (guarded CDC cistern disinfection coach that refuses untreated or unknown water and missing safety confirmations); `offgrid neighbor-skills` (opt-in revocable local skill map with area and short grid labels, no GPS); `offgrid migration` (seasonal move dates, checklist and phase, no weather or traffic feed); `offgrid scrap-metal` (possible-match sorting only and cut-plan refusals for sealed, fuel, unknown, coated, lead-risk and torch work); and `offgrid night-power` (night load priority planning against an owner watt budget with no hardware control and no change to notification quiet hours). Shared verified sources add seven official NWS and CDC records for snow loads, snow storms, ice dams, shoveling, cistern safety, bleach safety and laundry hygiene. Review fixes: reject non-finite numbers (NaN and infinity) in all numeric inputs; snow load alerts stay open until `ice-load acknowledge`; road-report now shares through the paired encrypted Convoy Telepathy mesh (`road` kind) instead of a plain spool, refuses unpaired sharing and receiving, drops queued sends when sharing is off, dedupes received reports, exits 1 for a queued report, does not mark a vanished outbox row as sent, and flags future observed times, and Telepathy adds the `road` kind, drops queued outbox rows when a share is turned off and can flush one kind; hidden heritage demonstrations and revoked neighbor details show only an inactive marker; laundry adds `reserve-revoke` to withdraw a name; tank-coach refuses volumes that give a zero-cup dose; scrap-metal `cut-plan` refuses items whose recorded tests suggest lead and a missing cutting method; battery-watch acknowledge tolerates a bad saved alert count; night-power keeps the plan note and checks the night window in local time when `--at` is not given; and all ten tools use the shared safety-text formatter. Tests in `tests/test_field_round11_priority5.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-twelve Tier 2 continuations add a second local follow-up batch for the same five round-ten tools with no accounts, API keys, telemetry, cloud, uploads, prices, checkout, hardware control or deletions: `offgrid mesh-internet quota-report` shows per-peer bundle quota use, remaining bundles and at-limit flags for the current window; `offgrid garden succession-apply` saves every round of a succession plan as a planting in one write and refuses without changes at the record limit; `offgrid swarm unit-brief` prints one unit's active tasks, cell status and hazard cells on the task maps; `offgrid overwatch beacon-history` lists owner-entered beacons with check-in gaps and late-gap flags; and `offgrid wifi-sensing needs-review` lists unreviewed events for honest feedback counts. Review fixes: Overwatch `review` now exits with status 1 when a late check-in alert exists, mesh `failover` treats `all` and `broadcast` as no destination filter, Wi-Fi feedback notes refuse medical claims before storing, garden succession plain output shows variety, bed and note, and all five tools use one shared safety-text formatter for their safety blocks. Tests in `tests/test_field_round12.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-eleven Tier 2 continuations add post-MVP local follow-ups for the five round-ten tools with no accounts, API keys, telemetry, cloud, uploads, prices, checkout, hardware control or deletions: `offgrid mesh-internet receipt-add` records owner-entered `delivered` or `failed` delivery receipts for a bundle (refusing quarantined bundles and inactive peers for delivery) and `failover` reports active and inactive routes, active consented peers and stuck bundles without automatic rerouting; `offgrid garden succession-plan` builds staggered planting dates and harvest windows from owner-entered maturity days, interval and rounds with overlap flags and no stored crop database; `offgrid swarm brief` prints a local handoff brief of open and active tasks, hazard or blocked cells, needs-help cells, consenting units and markers with no live tracking or messages; `offgrid overwatch review` flags missing contact, meeting place, last-known place, missing beacon or late check-in gaps and `drill` simulates one check at a chosen time with no state change or messages, while drone control stays unimplemented; and `offgrid wifi-sensing drift-check` compares owner-entered calibration runs against an owner-set tolerance and `report` gives an unverified local study report with the owner-feedback false-alarm rate only, still refusing medical claims and claiming no radio or CSI access. Tests in `tests/test_field_round11.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-ten Tier 2 phone-hub follow-ups add five local, offline tools in build order: `offgrid mesh-internet` (Mesh Internet From Nothing: local `ogm-` access keys stored only as salted PBKDF2 hashes and shown once, consent-gated peers with revoke and block, active/inactive relay routes, quota-limited store-and-forward bundles, quarantine and abuse reports, hidden Convoy channel key status, no internet gateway); `offgrid garden` (Garden That Feeds You: owner-entered planting days harvest forecast, unit-only harvest totals with no prices, preservation safety gates that require pressure canning and tested recipes for low-acid food, refuse boiling water or electric multi-cookers for low-acid canning and unknown acidity, and warn on freezing, drying, root cellar and fermenting); `offgrid swarm` (grid mapping first with cell statuses and markers, then consent-gated units, sequential one-task-at-a-time planning, coordinated non-duplicating assignments with conflicts, hazard-cell task refusal and needs_help alerts, no drone, robot or live tracking); `offgrid overwatch` (Guardian Overwatch MVP: consent-based beacons, inactivity watch and overdue checks, owner-entered last-known labels, trusted-contact plans with `messages_sent: 0`, FAA drone legal notes and refusal of drone commands, hidden Convoy key status); and `offgrid wifi-sensing` (Wi-Fi sensing research track: consent-gated studies, calibration logs with a 3-run owner minimum, unverified motion and presence events, owner feedback false-alarm rate, strict refusal of medical, fall, breathing and vital-sign claims, no Wi-Fi radio or CSI access). Shared verified sources extended with 12 official records from CISA, FTC, CDC, USDA FSIS, FAA, FCC and NIST. Tests in `tests/test_field_meshnet.py`, `test_field_garden.py`, `test_field_swarm.py`, `test_field_overwatch.py`, `test_field_wifisense.py` and `test_field_round10_cli.py`. Code-review fixes keep the Overwatch subcommand name intact by moving the drone request flag off the shared `command` destination, seed Swarm coordinated plans with cells already in progress so two units are never sent to one cell, switch Wi-Fi medical-term checks to whole-word matching so words such as rainfall, falling, healthy and hearth are not refused, refuse Garden writes at record caps instead of silently dropping the oldest records, and mark harvested plantings as harvested instead of overdue. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-nine field follow-ups add ten local, offline tools in build order with priority item 4 first: `offgrid shelter` (scavenged-material temporary shelter planner with exposure and material hazard warnings, complete safety blocks, owner checklist and owner-recorded verification that is never a safe-room or structural certification); `offgrid shade` (approximate offline sun position and shadow estimates plus summer/winter passive cooling designs); `offgrid graywater` (gray water source blocking for toilet, kitchen and dishwasher water, EPA-based reuse rules that refuse drinking, edible crops, above-ground spray and toilet flushing, 24-hour storage limit, local health department rules note); `offgrid tracks` (13-animal local track and sign catalog, possible-match scoring only, hashed photo references without image analysis, rabies and wildlife safety); `offgrid meds` (local medicine list and supply forecast with low-supply, refill, expiry and storage alerts, no refill ordering or automatic reminders, sensitive-data privacy note); `offgrid commons` (shared fridge/freezer/pantry inventory with temperature readings, 4-hour fridge, 24-hour half-freezer and 48-hour full-freezer outage windows, claim history and no prices or payments); `offgrid roof` (owner roof and leak log with ladder, fall, wet-weather and electrical stop-and-get-help warnings, hashed photos and owner-recorded verification); `offgrid water-witch` (honest groundwater clue notebook using USGS valley, plants, surface water and well-record indicators, explicitly no dowsing basis or water guarantee); `offgrid explorer` (explicit parent-consented kid-safe quest checklists with parent approval, parent-visible log, kid-safe child view, no learning content, chat, location tracking or network); and `offgrid town-run` (local errand stops with priority, service time, time windows, max minutes and a nearest-neighbor heuristic over owner-entered grid points, no maps, traffic, prices or guarantees). Shared verified sources extended with 13 official records from Ready.gov, EPA, CDC, FDA, USDA FSIS, OSHA and USGS. Tests in `tests/test_field_shade.py`, `test_field_graywater.py`, `test_field_tracks.py`, `test_field_shelter.py`, `test_field_meds.py`, `test_field_commons.py`, `test_field_roof.py`, `test_field_dowsing.py`, `test_field_explorer.py`, `test_field_townrun.py` and `test_field_round9_cli.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-eight phone-hub field follow-ups add five local, offline tools in build order 6, 8, 4, 7, 5: `offgrid angel` (consent-based baseline learning, multi-signal agreement, local gentle voice check and grace period before escalation, honest no-automatic-contact escalation, and refusal of cameras in private spaces); `offgrid land-time` (consent-gated local capture, injected local NPU tagging at capture or honest unavailable message, hashed media copies, routine event metadata cycled to an archive without deleting originals, and metadata-only voice search); `offgrid telepathy` (mesh positions, status and pins and generic town posts over the existing encrypted convoy pairing and radio, consent-gated shares, store-and-forward outbox and three-hop relay, honest last-heard times with stale and unknown labels, and unverified peer pins); `offgrid blackout` (neighborhood board on the same mesh kit with a one-press blackout report, resolve, neighbor posts, store-and-forward, honest last-heard times and drill mode that blocks real reports and keeps drill history); and `offgrid house-heal` (detect-reroute-guide-verify home recovery with critical stop-and-get-help for gas, CO, fire, smoke and electrical faults, refusal of backfeed and unsafe options, owner-recorded verification with qualified sign-off for critical work, and photo-recorded swaps verified only by both photo hashes and owner confirmation). Shared verified sources extended with CDC older-adult falls, Ready.gov power outages and Red Cross generator safety. Tests in `tests/test_field_angel.py`, `test_field_landtime.py`, `test_field_telepathy.py`, `test_field_blackout.py`, `test_field_househeal.py` and `test_field_round8_cli.py`. No real NPU, camera, microphone or radio hardware is tested or claimed. Code-review fixes tighten `house-heal` verification (all guide steps done, a recorded safe reroute for non-critical faults, and refusal of before/after photos with identical contents), keep `land-time` metadata from dropping at the 2,000-event cap by archiving overflow first, update Blackout own-post queued flags on `flush`, add `--radio PATH` to Telepathy and Blackout for shared local multi-rig use, and let `angel setup` save call contacts with `--contacts`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-seven field follow-ups add ten local, offline tools, with heat/cold survival and first aid voice coach done first: `offgrid survival` (NWS heat index and wind chill formulas, sourced heat risk and frostbite bands, hypothermia body-temperature check, wet-cold notice and indoor fuel-heater CO warning); `offgrid first-aid` (seven sourced scenarios with call-emergency-services-first lines, why/recognize/steps/get-help/sources, local-only speech and hands-free next/previous/repeat/stop voice commands); `offgrid sky` (40 bright stars, low-precision planet positions, approximate ISS passes only from a local TLE file, and Sun-viewing safety); `offgrid soil` (pH and EPA lead guidance, hashed photo reference without image analysis, and scavenged amendment safety for compost, wood ash, manure and more with a do-not-use stop for unknown material); `offgrid sound` (consent-based, revocable microphone recording, owner import, hashed audio clips and search); `offgrid water` (local source notes, sourced boiling and storage steps, chemical/fuel and floodwater warnings, with no invented doses); `offgrid market` (owner-priced label text or SVG, local sales bookkeeping and local-rules note; guardrail conflict resolved with no price database, price suggestion, checkout, payment or publishing); `offgrid interchange` (owner-recorded salvage fitment notes labeled unverified, safety-critical part detection and NHTSA/PHMSA/BAR warnings); `offgrid quiet` (consent-gated quiet hours for non-urgent OffGrid notices only, critical alerts always pass, never touches physical smoke or CO alarms); and `offgrid sleep` (local dream journal, sleep logs and NHLBI/CDC sourced sleep coach). Shared sources extended in `offgrid/field_sources.py`; tests in `tests/test_field_sky.py`, `test_field_soil.py`, `test_field_sound.py`, `test_field_water.py`, `test_field_survival.py`, `test_field_market.py`, `test_field_interchange.py`, `test_field_quiet.py`, `test_field_first_aid.py`, `test_field_sleep.py` and `test_field_round7_cli.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-five field follow-ups add ten local, offline tools with a shared verified source registry (`offgrid/field_sources.py`): `offgrid translator` (24 Spanish/English emergency, medical and mechanical cards with local speech only and honest no-engine messages); `offgrid tools` (borrowed-tool ledger with due dates, copied and hashed condition photos, and consent-gated mesh send/receive over the existing convoy radio transport); `offgrid weather` (local sensor or manual history, clearly labeled local trend estimate, frost cues with OffGrid conservative defaults, user-set wind limit and arroyo/wash watch); `offgrid greenhouse` (vent/fan/water decisions only from user-set thresholds, frost alarm with frost hold, off-by-default autopilot with manual override, crop calendar using only user-entered days, CO and ventilation safety); `offgrid medical` (consent-gated encrypted medical vault using existing ChaCha20/PBKDF2/HMAC backup encryption, passphrase never a normal argument, owner-confirmed QR summary with only selected sections); `offgrid livestock` (fence breach, trough low only with a user-set level, movement, heat signs with vet stop line, coyote note summaries); `offgrid seeds` (plantings, germination math with cited extension bands, yields, saved seed viability, swaps); `offgrid workshop` (safety spotter for missing eye protection, loose clothing near rotating tools, solvents near heat, guards and lockout, with why, recognition, safe setup, get-help lines and OSHA/CDC/CPSC sources; camera checks use only an injected local detector and never claim to see); `offgrid camp` (shared water/power/fuel spare capacity, generator 20 ft outdoor layout checks, quiet hours and perimeter notes); and `offgrid story` (local-only transcription hook, searchable oral history, owner-named JSON backups with SHA-256 verify and non-destructive restore). No prices, accounts, API keys, telemetry or cloud; safety claims keep why, recognition, safe procedure, stop-and-get-help and verified sources. Tests: `tests/test_field_translator.py`, `test_field_tool_ledger.py`, `test_field_weather.py`, `test_field_greenhouse.py`, `test_field_medical.py`, `test_field_livestock.py`, `test_field_seed.py`, `test_field_workshop.py`, `test_field_camp.py`, `test_field_story.py`, `test_field_round5_cli.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Scavenging and recycling upgrades for round-two items 8 and 9: every parts library hazard flag now carries a full safe path (what the hazard is, how to spot it, protective equipment, handling, cleaning, testing, storage, do-not-use, proper disposal, recycling and official sources) across lithium batteries, capacitors, refrigerant systems, CRT and e-waste, fuel and gas containers, compressed gas, asbestos, lead paint, mercury, smoke detectors, sharps, mold or contamination, mains voltage and unknown chemicals; `offgrid parts recycling [ID]` gives sorting, decontamination, local-rule questions and when disposal is correct; every repair plan, stop card and outside-scope card lists reuse, salvage, recycle and buy-new branches with safe steps, get-help lines and recorded provenance. New shared module `offgrid/field_recycling.py`; tests in `tests/test_field_recycling.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-two field follow-ups add nine local, offline tools: beginner-proof `offgrid update` with signature check and automatic rollback to "You are back on the working version"; an honest 0-100 `offgrid health` score where unknowns never count as green; a reviewable daily `offgrid digest` of automatic actions, alerts and decisions; a freeze and leak `offgrid guardian` with conservative sourced thresholds, escalating alerts, optional confirmed-leak valve shutoff and manual override (simulator-tested only); a generator and fuel tracker (`offgrid power`) with maintenance reminders and CO-safe autostart interlocks that are off by default; opt-in local-only `offgrid voice` with a wake word, visible listening indicator and five commands; consent-based `offgrid convoy` alert and location sharing over a Meshtastic-ready transport with default-off sharing, revocation and key rotation; a local scavenger's `offgrid parts` library with photos, hazard flags and explicit export only; and an offline `offgrid repair` companion with safety stops and real Library manual citations. No prices, accounts, API keys or telemetry. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- The Command Center adds an explicit, off-by-default **loopback local-model endpoint** mode so a High-kit trial can use an Ollama model such as `muse-glimmer-1.5` without cloud access. It accepts only loopback hosts (`127.0.0.1`, `localhost`, `::1`) with an OpenAI-compatible URL ending in `/v1`, pins the resolved loopback addresses, disables proxies and redirects, uses no API key or cloud fallback, and takes priority over the embedded model and LAN peer. OffGrid does not start, stop, download or guard the external server; embedded model proof and the live resource guard do not cover it, and replies mark the source as external. The card adds a read-only **Check endpoint** button (`GET /v1/models`), copyable Linux/macOS/Windows Ollama setup steps, a chat header and model pill active-route status, and backup/restore coverage for the saved settings. The card keeps the last check result and time until a field changes or the page reloads, shows the model list on demand and close matches for a missing model name, and adds an explicit **Use this endpoint** confirmation after the model is listed. The Control page adds a **Chat route** status card, `offgrid command --check-loopback` prints the same reachable and model-listed result, and endpoint check failures and route changes are kept in the redacted local activity log. The backup guide documents the included endpoint settings. See [docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md), [docs/COMMAND_BACKUP.md](docs/COMMAND_BACKUP.md) and [docs/MODEL_KITS.md](docs/MODEL_KITS.md).
- Guided data safety (`offgrid data-safety backup|drill|pack`) wraps encrypted Command Center backups, restore drills, and signed field-pack checks with one plain **Your data is safe.** / **Your data is NOT safe yet.** verdict and a next step. Passphrases come from a private file or environment variable. See [docs/DATA_SAFETY.md](docs/DATA_SAFETY.md).
- A power budget planner (`offgrid power-plan`) estimates daily solar balance, battery-only runtime, and shed order from user-entered panels, battery capacity, and loads. Defaults (3.5 sun hours, 15% loss, 50% depth of discharge) are labelled assumptions, and priority 1 (keep) loads are never suggested for shedding. See [docs/POWER_PLANNER.md](docs/POWER_PLANNER.md).
- A Meshtastic alert bridge (`offgrid meshtastic status|setup-channel|test|send`) moves real RV Hub alerts through a local loopback gateway. It defaults to test mode, stores a private channel key with private permissions, treats public LongFast as an explicit bonus, refuses simulated hub states, and states that coverage depends only on nodes the customer owns. See [docs/MESHTASTIC.md](docs/MESHTASTIC.md).
- Teach mode (`offgrid teach topics|plan|handout|class-create|progress|class-show`) gives instructors lesson plans, printable Markdown/HTML handouts, and local class progress under `.offgrid/teach/classes`. It reads Learning Center content read-only. See [docs/TEACH_MODE.md](docs/TEACH_MODE.md).
- Field-pack content packs (`offgrid content-pack list|build|verify`) build offline lesson/manual packs for survival, RV, and radio with the existing signed field-pack mechanism and record provenance inside each pack. See [docs/CONTENT_PACKS.md](docs/CONTENT_PACKS.md).
- A plain-language security report (`offgrid security-report`) states what is encrypted, what stays local, what can leave only on purpose, and how to verify it. It runs local self-checks for the loopback rule, encrypted backup round trip, and Ed25519 signing, and flags mismatches instead of claiming success. See [docs/SECURITY_REPORT.md](docs/SECURITY_REPORT.md).
- Demo mode (`offgrid demo-mode`) starts an isolated RV Hub demo in `.offgrid/demo/rv-hub` (or `rv-hub/demo-data`) with a fake RV, fake sensors, a guided tour, a DEMO banner, and no hardware adapter, leaving real data untouched. See [docs/DEMO_MODE.md](docs/DEMO_MODE.md).
- A plain-language first run (`offgrid first-run`) checks the computer, picks a model that fits, and ends with one clear **You are protected.** or **You are not protected yet.** status with a next step. Every term has a plain definition, and `offgrid setup` prints the same status. See [docs/FIRST_RUN.md](docs/FIRST_RUN.md).
- A hardware fit checker (`offgrid fit`) reads CPU, RAM, GPU, and free storage, names the kit tier (Broke Boy phone/Pi, Starter, Mid, or High / small server room), lists which local models fit with honest limits, and shows power budget arithmetic only from user-entered numbers. Meta Muse Glimmer 1.5 stays a High-tier candidate only per `docs/MODEL_KITS.md`. See [docs/FIT_CHECK.md](docs/FIT_CHECK.md).
- The RV Hub sensor simulator now has named teaching scenarios (typical day, low battery, tanks full, night motion, cold night) with fake temperature, water, battery/solar, motion, and tank data. Every simulated state, history sample, event, and alert is marked SIMULATED, simulated records are never loaded by a hardware adapter, and the simulator is refused while a real adapter is active. See [rv-hub/README.md](rv-hub/README.md).
- Model and kit planning adds a parked High-tier candidate profile for Meta's Muse Glimmer 1.5 with hardware gates, a do-not-promise rule, local endpoint and Command Center integration notes, and exact sale test steps; it stays out of the bundled catalog and small tiers stay on small models. See [docs/MODEL_KITS.md](docs/MODEL_KITS.md).
- Learning center upgrades add a verified offline source-card registry (publisher, edition, official URL, licence, attribution, check and review dates, local caveat) for every starter topic, worked examples, plain-word glossaries, teach-back model answers, a second-miss worked-example rescue, read-aloud lesson prompts, and a 5-minute zero-knowledge **Start here** mission with spot-the-mistake, manual-lookup and branching-scenario steps. Onboarding gains **I am not sure yet**, region, units and an optional local emergency number; lessons show a local-context reminder. Mastery now uses practice chances (target seven) plus a delayed review pass and shows New, Practiced, Mastered and Due for review states; streaks get one grace day, same-day repeats give reduced XP, and the Learn page shows source cards and state labels. See [docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md).
- Follow-up round eight adds verified runtime downloads with a required SHA-256 (`offgrid runtime download`), reversible combined app and runtime updates (`offgrid runtime combined`, dry run until `--apply` is given), and a shared transactional replacement helper used by runtime updates, easy setup, and the full-bundle builder. Backup schedules can run a restore drill after creation, old kept drill folders are removed with `offgrid command-backup cleanup-drills`, field packs show signature trust and keep up to five previous generations (`field-pack keygen`, `--keep-previous`, `rollback --generation`), and the Security view adds a confirmed local Studio access-key rotation. The offline coding benchmark saves bounded local history, a local **What changed** view reads `CHANGELOG.md` (`offgrid whats-new`, `/api/whats-new`), doctor and readiness report runtime update health, standalone runtime installs and rollbacks refresh the install manifest, and CI adds a focused macOS job for runtime, backup, field pack and security tests. See [docs/RUNTIME_UPDATE.md](docs/RUNTIME_UPDATE.md), [docs/WHATS_NEW.md](docs/WHATS_NEW.md), and [docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md).
- Security center now protects and verifies `.offgrid` state permissions on Windows. State folders get an owner-only DACL and owner, guided permission fixes support owner-only tightening with undo on Windows as well as POSIX, and local hub key rotation clears paired devices and pending pairing codes with an undo snapshot and a confirmation warning. See [docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md).
- `offgrid runtime status|check|install|rollback` adds a verified runtime updater for `llama` and `python`. It checks active local servers, coordinates with easy setup and the install transaction lock, stages and health-checks a candidate, keeps one previous runtime, uses a durable swap marker to restore interrupted swaps before final checks pass, reports failed candidates for diagnosis, and warns in `runtime status` until recovery runs. See [docs/RUNTIME_UPDATE.md](docs/RUNTIME_UPDATE.md).
- Field packs can be signed and updated with Ed25519 signatures and one previous generation for rollback (`offgrid field-pack sign`, `rollback`, and `update --sign-key`). The pack keeps the previous generation by default; `--no-previous` disables it. See [docs/FIELD_PACK.md](docs/FIELD_PACK.md).
- Command Center backup adds a restore drill (`offgrid command-backup drill` and the **Test restore** button). It restores a backup into a temporary folder, checks files, hashes, links, secrets and cleanup, and leaves the real workspace unchanged. A failed drill returns an error and lists the failed checks. See [docs/COMMAND_BACKUP.md](docs/COMMAND_BACKUP.md).
- `offgrid field-pack update PACK --source APP` refreshes an existing verified pack in place: it rebuilds the runtime and README, keeps model and library entries unless selected, leaves unchanged folder files in place instead of copying them (so models are not rewritten even on FAT or exFAT), copies stored bytes for zip packs, verifies the result, and leaves the old pack unchanged on failure or recovers it on the next update after an interruption. `--dry-run` previews the change, and `--no-library` removes all library files. See [docs/FIELD_PACK.md](docs/FIELD_PACK.md).
- Offline coding benchmark (`scripts/offline_coding_benchmark.py`) runs small coding tasks through the real agent team with a local model, checks each result independently, and reports pass rate, duration, and changed files; it can save baselines, compare runs and flag regressions, and non-loopback endpoints are refused by default. See [docs/CODING_BENCHMARK.md](docs/CODING_BENCHMARK.md).
- The Command Center real-browser check now also audits visible controls for accessible names through Chromium's accessibility tree (with a self-test probe), checks keyboard focus, color contrast, 200% zoom, reduced-motion support, all nine views for horizontal overflow at 390px, and the Field large-text mode at desktop and phone widths. Input focus keeps a visible keyboard outline.
- Command Center follow-up round seven adds a bounded local activity log (newest 50 redacted events in `.offgrid/command-center/activity-log.json`, kept local and not backed up) for backup creation, backup verification, security actions, AI fix runs, the private lock, and field guidance reviews; a **Verify** button on each scheduled backup row; a confirmed **Clear history** button for **Past fix runs** that keeps the latest fix report; and a backup verification warning on the overview with a button that opens the system backup settings.
- Command Center follow-up round six adds a confirmed **Discard copy** button for security undo entries, a bounded **Past fix runs** list with undo links and report export, backup verification dates with a 30-day warning when the newest scheduled backup is unverified or old, and a combined **Local activity** timeline for security notes, backups, AI fixes, private lock events, and field guidance reviews. The new history file is included in encrypted Command Center backups; undo copies stay local and are not backed up.
- Security center adds a confirmation-gated **Start AI fix** button when local checks find issues. The confirmation names the exact safe actions that can run now (tighten private permissions on POSIX, revoke stale paired hub devices, redact detected literal secrets in workspace text files with undo, verify runtime/model hashes), and the server applies only that confirmed set. The local AI orders the actions and lists manual steps; OffGrid rechecks, records undo entries and a redacted report in `.offgrid/command-center/security-autofix.json`, and lists manual steps for issues that cannot be fixed safely. It never runs shell commands, changes firewalls, or uses cloud services.
- New laptop **OffGrid Command Center** (`offgrid command`): a local loopback control terminal with first-run system limits, an app-owned on-demand embedded llama.cpp/GGUF model (no Ollama required), an interactive AI-driven learning game with unlimited starter and custom topics, prioritized from user goals and progress, plus Hub, Security & Drone Center, Library, Coding, and System & Model sections. See [docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md).
- Command Center follow-up round four adds saved field packet presets with lock encryption, public-only global search while locked, lock guards for backup verify, inspect, preview, and restore routes, read-only CLI lock guards with `--allow-locked` overrides for `field-pack build/install` and `command-backup create/restore`, and route-manifest tests that check every allowed route has a handler and a lock policy.
- Command Center follow-up round five verifies each scheduled backup after creation and removes a failed new backup while keeping older copies, adds a live preset summary with item counts and missing items plus Markdown and plain-text packet downloads, adds a confirmed local field guidance review date that updates freshness in the page and packets, and records the time and reason for each private lock in the panel and overlay. Real-browser checks cover the new status lines and review flow. Real phone testing still follows [docs/PHONE_FIELD_CHECKLIST.md](docs/PHONE_FIELD_CHECKLIST.md).
- Command Center usability follow-ups add shareable view links, multiple local saved chat threads with rename, delete, and Markdown export, a resume-lesson card, global local search, and keyboard, screen-reader, and mobile improvements. The Learn game adds topic progress, weak-spot clearing, a review planner, practice drill filters, cancelable AI lesson requests with offline fallback, and custom topic edit, archive, and delete controls.
- Command Center field and tooling follow-ups add printable field cards, audio speed, a read-only local voice label, and large-text controls, a library notes manager with tags and related items, batch manual import, hub device activity and guard-event filtering, coding file tree open/create/rename/delete actions, workbench diff export, drone mission reports with telemetry freshness, model disk use/removal and last-backup reminders, dated security report export, and the offline `scripts/control_followups_smoke.py` API smoke check. Writes, deletes, removals, and restores still need explicit confirmation; drones stay read-only and nothing uses a cloud service.
- Command Center follow-up round three adds streamed local chat replies with partial words and immediate Stop (`/api/model/chat/stream`), bounded local source citations with open links and Save answer as note, a pre-restore encrypted safety backup that aborts restore on failure, backup reminder and rotation settings that never store the password, an optional no-recovery password lock that encrypts private notes and chats at rest with idle and page-close locking, field guidance freshness status and review dates, a one-click Field kit for packet, backup, and phone pairing, model health inspection and named-file repair with explicit download consent, a masked support bundle export, and unified partial-download cleanup. Real iPhone and Android testing still follows `docs/PHONE_FIELD_CHECKLIST.md`. See [docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md).
- Command Center follow-up round two adds server-side chat cancel, disk-plan checks and download speed/ETA/resume details, readiness and privacy copy reports, local privacy cleanup for partial downloads and expired trash, disk-backed note drafts with one-step note undo, 30-day trash preview and expiry with Undo toasts, capped backup previews with mixed-restore warnings, field packet contents lists and print page breaks, Field pairing with QR test and update notices, a split HTTP module and local control scripts, `.gitattributes` line-ending rules, and a CI browser job with an offline fake chat provider. Real iPhone and Android testing still follows `docs/PHONE_FIELD_CHECKLIST.md`. See [docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md).
- Command Center follow-up reliability tools add real-browser checks (`scripts/control_browser_check.mjs`), Chat stop/retry/edit and a memory meter, background model downloads with progress, cancel, and partial cleanup, a System readiness self-check, local trash and undo for notes, manuals, and chats, printable field packets, backup change tracking and verification, a local storage and privacy dashboard, in-page note drafts with conflict warnings, a read-only Coding Git view, an installable `/phone/field/` home-screen page, split backend helper modules with one shared model status source, and expanded smoke coverage. See [docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md).
- Command Center follow-ups add a real model proof and fit card (`offgrid model-proof`), a live resource guard for the saved RAM/disk limits, and a real-device phone hub proof checklist with the read-only `scripts/termux_real_check.sh` helper. Automated tests still use fake runtimes except when you run the real proof. See [docs/MODEL_PROOF.md](docs/MODEL_PROOF.md) and [docs/REAL_DEVICE_PROOF.md](docs/REAL_DEVICE_PROOF.md).
- Offline USB field packs (`offgrid field-pack build|verify|describe|list|install`) carry the pinned engine, chosen models, and selected library files in a hash-checked folder or zip, install without network, keep `.offgrid` state, and restore the old files on failure. See [docs/FIELD_PACK.md](docs/FIELD_PACK.md).
- **My manuals** imports local text, Markdown, RST, HTML, EPUB, and PDF (with a local `pdftotext` extractor) into the workspace library, indexes them with page/section/line citations, and adds `offgrid library import`, `manuals`, `manual-search`, `manual-read`, and `manual-remove`. Imported files stay local and are treated as untrusted data.
- Project-based learning adds optional projects and templates, curated field tasks for all starter topics, a non-punitive teach-back step, weak-point spaced review, source notes, and matching manual citations at lesson start. Older saved learning state still loads.
- New coding workbench shows a before/after change, applies or rejects it with explicit confirmation, runs only bounded `unittest`/`pytest` checks, keeps undo points, and offers hint-only mode. It is not an autonomous team; the model does not edit files on its own.
- Offline safety evaluation suite (`offgrid safety-eval`, `python -m offgrid.safety_suite`) checks unsafe lesson requests, bad model output, hidden instructions in context or imported text, and secret redaction. Learning validation now scans all student-visible fields, labels local context and mistakes as untrusted data, and redacts provider error notes. See [docs/SAFETY_EVAL.md](docs/SAFETY_EVAL.md).
- Encrypted Command Center backup, restore, and move use one passphrase-protected file (`offgrid command-backup create|inspect|preview|restore|drill`). Backups include small state, projects, guides, notes, and My manuals, and exclude secrets, TLS keys, tokens, models, runtimes, and library collections. Restore verifies the passphrase, integrity, and paths first and rolls back on failure. See [docs/COMMAND_BACKUP.md](docs/COMMAND_BACKUP.md).
- Guided security actions add preview, explicit apply, undo, and a redacted audit log for tightening private file permissions (POSIX and Windows), rotating local hub access, revoking paired hub devices, redacting detected workspace secrets, verifying runtime/model files, and showing firewall hints. OffGrid never changes the system firewall and cannot promise a machine is secure.
- The drone center can read an optional read-only telemetry snapshot from a private-LAN or loopback JSON bridge for preflight inputs. It never sends arm, takeoff, mission upload, or any write command, and a separate adapter plus confirmation is still required for real flight.
- New field mode gives offline emergency cards (first aid, water, fire, power), checklists, simple typed voice commands, local text-to-speech only (no cloud voice; it says when no local engine is available), and a low-battery/heat pause for heavy model work.
- The Command Center can optionally use a trusted OffGrid peer on the private LAN for heavy model tasks. Peer use is off by default (`allow_peer=false`, mode `embedded`), only private-LAN fleet peers are used, source labels are shown, tokens stay hidden, and the embedded model remains the fallback.
- The phone hub has a verified local update command:
  `sh scripts/termux_hub.sh --update <release.zip>`. It checks the detached
  release manifest signature with the pinned key, checks the ZIP and install
  manifest, keeps state, models, logs and other user files, restarts the hub,
  and restores the previous files and hub if the new hub fails its health
  check. See [docs/TERMUX_HUB.md](docs/TERMUX_HUB.md).
- The phone hub now has per-device pairing and session control. A LAN device
  can sign in with a one-time code from the Studio sign-in page or
  `sh scripts/termux_hub.sh --pair [LABEL]`; each device has a label and its own
  revocable session in the new Studio **Hub → Devices** panel or with
  `--devices`, `--revoke <ID>` and `--revoke-all`. See
  [docs/TERMUX_FEATURES.md](docs/TERMUX_FEATURES.md).
- The local voice loop is now complete. `termux_voice_setup.sh --tts-model`
  downloads a pinned Piper reply voice and lexicon with SHA-256 checks, the
  loopback helper serves `POST /tts` WAV replies, and Studio plays local speech
  with a visible browser-speech fallback. The hub and boot hook start and
  supervise the helper (`OFFGRID_HUB_VOICE_AUTOSTART=0` disables it).
- Studio has optional local HTTPS with `--https` / `OFFGRID_HUB_HTTPS=1` and
  `--tls-address`. It creates a private certificate, prints its SHA-256
  fingerprint for the browser warning, marks cookies `Secure`, and enables
  secure-context browser features without exposing the hub to the internet.
- Shared chat history and memory live on the hub. Studio auto-saves chats to
  private hub state, **Hub → Chats** lets another signed-in device open or
  continue a conversation, and explicit export and confirmed delete paths cover
  chats and memory.
- Encrypted hub backup and phone migration use
  `sh scripts/termux_hub.sh --backup FILE` / `--restore FILE` or
  `scripts/termux_backup.py`. One passphrase-protected file holds chats,
  settings, memory, peers, guides and battery settings; models and secrets such
  as access keys, session cookies and TLS keys are excluded. Restore verifies
  the passphrase, MAC and archive paths before writing and refuses an unsafe
  destination.
- **Hub → Wall lock** adds a quick PIN, auto-lock and a full-screen lock overlay
  with access-key fallback. The PIN is stored as a salted PBKDF2 hash with
  failed-attempt backoff; locking does not sign out other LAN sessions.
- Battery-guard pauses, resumes and unavailable readings are now visible: the
  hub records a reason in `guard-events.json`, posts a Termux notification and
  prints `last event: ...` in `--status`; the watchdog treats a pause as paused,
  not a crash. Studio shows a guard banner and chats run through a FIFO
  one-at-a-time queue with cancel and a cool-down after heavy jobs. See
  `OFFGRID_CHAT_QUEUE_LIMIT`, `OFFGRID_CHAT_COOLDOWN_SECONDS` and
  `OFFGRID_CHAT_HEAVY_SECONDS`.
- Fleet peers can be woken over the private LAN. Save a peer MAC with
  `offgrid fleet add ... --mac` or `offgrid fleet set-mac`, then use
  `offgrid fleet wake NAME` or the Studio **Wake** button; only private LAN
  broadcast targets are accepted. The fleet registry now reloads live, moves a
  peer found by name on a changed address, and `offgrid fleet --fleet doctor`
  checks firewall, token, model and a small chat without printing tokens.
- `python3 scripts/termux_selftest.py [--json]` is a read-only phone self-test
  for key mode, port, health, battery source, wake lock, notifications, boot
  hook, watchpet, model load, peers and voice helper; its shareable report has
  no secrets. `scripts/termux_battery.py defaults --json` exposes the shared
  guard defaults and state rules, and `probe`/`check` now print a
  `termux-api fallback:` line when the Termux:API battery source fails and
  sysfs supplies the reading.
- The private-data guard scans tracked files and public ZIP archives for
  local account paths and an optional private deny-list supplied through the
  `OFFGRID_PRIVATE_TERMS` secret. It never prints a matched value. The Tests
  workflow runs it as a required check.
- `scripts/termux_battery.py probe` is a read-only Termux battery check. It
  prints the chosen source and raw value, percentage, temperature, charging
  state, active guard policy, and guard decision without changing hub state.

### Changed

- CI reuses the verified wheel and macOS Intel runtime archive instead of
  downloading them again, checks every pinned Python runtime archive and tree
  digest (the four POSIX archives also run through the shell launcher
  verifier), and adds a weekly macOS workflow for the arm64 first-run smoke
  test and the full Python suite. The macOS and Linux first-run launcher prints
  the current runtime step during long waits and reads each file's mode and
  size with one `stat` call. A test guard now rejects raw Python local HTTP
  server classes, `wsgiref` factories and constant-string `getattr` lookups in
  the app, scripts and tests so binding never waits on reverse DNS lookups.
  See [docs/CI.md](docs/CI.md).
- Every third-party GitHub Actions use in `.github/workflows/` is pinned to a full commit SHA, a test enforces the pins, and the build tool pin moves to `setuptools` 84.1.0 to clear two Dependabot alerts. See [docs/CI.md](docs/CI.md).
- The full test suite runs in balanced parallel shards on Ubuntu and Windows,
  and Windows CI now runs Python 3.9, 3.10 and 3.12.
- Subprocess output in the shipped code and scripts is decoded as UTF-8 with
  replacement instead of the Windows system code page.
- Training scan-cache directory fingerprints include entry names and kinds,
  so files added in the same Windows timestamp are still detected. Shared
  immune block writes advance the state mtime strictly forward so another
  process sees fast block and unblock changes.

- Guide check marks now save in a small `<guide>.progress.json` file beside
  the Markdown. They survive a browser reset and move with the guide to another
  device. A saved Markdown guide opens as an interactive checklist without a
  local browser cache, and the sidecar stores item indexes and a checklist
  fingerprint, not the guide text.
- The RV Hub keeps a bounded local history of battery charge, solar, load,
  fresh, grey and black tanks and inside, outside and battery temperatures.
  It samples once a minute for seven days, stores only on the hub in
  `history.json`, and shows 24-hour and 7-day charts. Old points are pruned at
  load and save. Hardware mode waits for a fresh, complete adapter read, charts
  break across gaps, and the file is flushed at most every five minutes and on
  shutdown.
- `offgrid memory insights` counts repeated words, phrases, warnings and
  corrections across accepted and pending lessons. It is deterministic and
  local, changes nothing, and has a `--json` form. This is the short insights
  pass for finding recurring mistakes without rereading old logs.
- The RV Hub power panel shows a load breakdown by base load, climate and
  outlets, so the total load can be read by area. The parts are scaled when a
  low battery caps the supplied load.
- `rv-hub/security-check.mjs` is a read-only configuration check for the hub. It
  checks the bind address, token/PIN choice, public origin, adapter transport
  and state-file permissions, and exits `2` on critical or high findings. It
  does not scan the network or change settings.
- `offgrid guide` turns a saved tutorial transcript, SRT or VTT captions into
  a draft Markdown checklist of steps, parts, tools and warnings, with safety
  checks for electrical, battery, propane, generator, solar, roof and water work.
  Unsafe instructions such as backfeeding, bypassed fuses or undersized wire go
  into a separate do-not-follow list, not the checklist. It is local and
  deterministic, needs no model or network, writes privately to
  `.offgrid/guides/`, and refuses to overwrite a guide without `--force`. It is
  a draft, not a safety certification. See [docs/GUIDE.md](docs/GUIDE.md).
- OffGrid Studio has a **Guides** action for the same local workflow: enter a
  saved transcript path, build the checklist beside the form, open saved drafts
  and keep check marks beside each guide in a small private progress file. It
  uses the shared parser and private guide store, and refuses to replace an
  existing guide unless **Replace a saved guide** is ticked. A saved draft from
  another tool opens as an interactive checklist when it has checklist items.
- The RV Hub climate panel shows relative humidity for the active zone, every
  zone and outside. Humidity is optional: an adapter that sends only
  temperatures still has a complete climate group. When the adapter omits
  humidity or its climate feed is not live, the readout says `not reported`;
  simulated values are marked `est.`.
- The Mechanic diagnosis plan shows a recall status banner. After a recall
  check, the equipment list shows a short badge (clear, count, urgent or
  failed). The banner and badge live only in the open page; recall results are
  still not stored.
- Saved Mechanic equipment keeps a local last-checked date. A reminder marks
  a recheck due after 90 days; the reminder is local text and needs no
  network. The date changes only after an online recall check you approve,
  and recall results are not stored.
- CPSC recall checks group reannouncements for the same product. The newest
  notice is first, and every official notice stays linked.
- The Mechanic keeps a private list of vehicles, generators, electrical equipment and appliances with make, model, serial, VIN, year and a manual link. Every diagnosis starts with stop conditions and safety, then gives tools, checks and official manual lookups; common brake, overheating, generator-output, cooling, leak, drain and breaker symptoms get focused checks, and a known make narrows the manual lookup to that maker's page. The new cited knowledge pack loads 34 lessons from 24 official sources into the pending Training queue; `mechanic train` is idempotent and review-gated. An optional one-time online recall check asks for clear consent, queries NHTSA or CPSC with only the approved fields, stores no results, and falls back to official links when offline or when the service fails. It does not control or repair equipment. Open **Mechanic** in Studio or use `offgrid mechanic`. See [docs/MECHANIC.md](docs/MECHANIC.md) and [docs/MECHANIC_TRAINING.md](docs/MECHANIC_TRAINING.md).
- NHTSA recall checks show urgent "do not drive" or "park outside" warnings
  first, with a count and the official notice link.
- NHTSA recall checks link to the full official campaign list when more than
  10 campaigns match.
- The Windows fleet peer can start at boot. The new
  `scripts/windows_fleet_startup.ps1 -Install` (elevated) registers an at-startup
  scheduled task that runs `OffGrid.bat fleet serve` through a hidden wrapper as
  SYSTEM, before sign-in; `-SignIn` is the no-admin Startup shortcut fallback.
  Both reuse the existing `.offgrid/fleet-token` and the port passed with
  `-Port` (default 8776), refuse to create a token when the file is missing, and start
  the peer again if it exits. The phone's saved peer and token keep working. Use
  `-Status` or `-Remove` to check or undo it; the log is `logs/fleet-peer.log`
  and does not contain the token. `-Status` says when Windows blocks the check;
  an unexpected task-query error stops with that error instead of looking like
  no task.
- OffGrid has a voice: witty, warm and brief. A shared prompt block asks the
  lead and the chat-only hub to support the next step without flattery and to
  keep jokes away from facts, risks and failures. The internal agents stay
  plain. The CLI banner shows it.
- The Termux phone hub can use a stronger LAN machine for the model while the
  phone stays the hub. Start `fleet serve` on the mini PC, register it with
  `fleet scan`, then start the hub with `OFFGRID_HUB_FLEET=1`. The chat-only
  hub now wraps its default model in the fleet provider, uses the peer when it
  answers, and falls back to the phone model. The phone model starts only when
  no peer answers, so it stays off while the peer does the work. Each chat
  reply says which computer ran it. `--status` reports the compute mode. The
  hub page shows each registered peer as awake, asleep, or awake with no
  model, and refreshes that state every ten seconds.
- Studio's phone voice panel has a **Local wake** path. A small English
  sherpa-onnx keyword-spotting model listens for **“Hey OffGrid”** through the
  loopback Termux helper and starts local push-to-talk. Chrome speech remains
  the fallback. `termux_voice_setup.sh --wake-model` downloads and checks the
  model and writes its keyword file.
- The Studio badge has a **Voice** control with a **“Hey OffGrid”** or
  **“Hey Studio”** wake word. Start it once, then speak a message hands-free;
  the reply is read aloud. It uses the browser's speech recognition and speech
  synthesis, which may need a network, and holds a screen wake lock while
  listening. Text chat and the fully local `offgrid chat --voice-chat` path are
  unchanged.
- The Termux phone hub has a watchpet: `scripts/termux_watchpet.sh --install`
  schedules a Termux:API job every 15 minutes. It alerts and restarts the hub
  after the hub or Termux stops, so the phone does not fail silently.
- The Termux phone hub has a `--sign-out-all` command. It asks you to type
  "sign out all" first, then stops the hub, clears every saved device sign-in,
  and writes a new access key, so a lost device cannot keep a long session.
  Add `--yes` to skip the question in a script.
- Studio's **Log out** button now asks for confirmation before it ends the
  browser session.
- The Termux phone hub now runs **chat-only** by default: the hub page and API
  talk directly to the local AI, with no planner, coder, reviewer, tester,
  lead, tools, file edits, shell commands, Home control, training or Phone
  gateway. The phone runs only the hub and the AI. Set
  `OFFGRID_HUB_CHAT_ONLY=0` to let the hub phone run the full team again. The
  hub records the mode in its private state folder, so `--status` reports the
  mode that is running, not the value in the current shell.
- The Termux phone hub starts at once on all interfaces and watches for the
  phone's Wi-Fi address every 10 seconds. When the address appears it prints
  the LAN URL and posts a Termux notification; if Termux:API is not ready, it
  retries the notification. It reports a changed address, and it reports the
  URL again after the network goes away and returns. If the address is missing
  for 60 seconds, it replaces the LAN URL notification with a "hub is on the
  phone only" notification and asks you to turn on Wi-Fi; each notification
  call has a 10-second timeout. Android 10 and later do not let a normal app
  turn Wi-Fi on; keep Wi-Fi on and let the phone reconnect.
- The phone page has an **AR field** view that overlays the components found on
  this computer and configured Wi-Fi devices on the phone camera. It uses real
  `DeviceManager` readings, not a mock inventory, and explicitly says physical
  direction is unknown because Wi-Fi discovery has no bearings. Selecting a
  component opens a read-only diagnostic sheet for every part, with ranges,
  warnings, endpoints and an All list for components beyond the eight labels.
  Plain HTTP keeps a phone-camera snapshot fallback; an optional local HTTPS
  server on port 8791 uses a private self-signed certificate so `getUserMedia`
  can work after the browser warning is accepted. The certificate, key and
  one-use ticket stay local, and no device writes were added.
- Android is supported through Termux. `scripts/termux_setup.sh` installs
  Termux's native `python` and `llama-cpp` packages, then starts the normal
  setup page. Setup detects Termux, uses the installed `llama-server`, and
  refuses to download the glibc desktop Linux engine that Android cannot run.
  The model still downloads into the OffGrid folder and works offline. The
  setup page also opens through `termux-open-url` when that helper is present.
  Termux keeps the setup install lock in private home storage because Android's
  shared `/sdcard` mount can reject `flock`; a `lockf` fallback covers other
  filesystems without it.
  The shell launcher uses `llama-server` from `PATH` for explicit commands on
  Termux, and the README covers 64-bit ARM Linux devices and the unsupported
  iOS/32-bit cases. A phone can also run as a keyed LAN hub:
  `scripts/termux_hub.sh` keeps a private Studio key and state under
  `$HOME/.offgrid/termux-hub`, binds Studio to the LAN, holds a Termux wake
  lock, restarts Studio after an unexpected exit, tracks the Studio and model
  processes with boot/start identity, and supports `--status` and `--stop`. A
  battery/thermal guard reads Termux:API or Android power_supply state, pauses
  Studio at 20% or 45 C, releases the wake lock while paused, resumes at 30% or
  40 C, and posts a high-priority Termux notification to unplug near 80% while
  charging. An optional charge
  switch runs trusted off/on commands at 80% and 75%, so a switched socket,
  relay or rooted phone can stay plugged in without holding at full. The
  commands are saved in a private config so status and stop work from a new
  shell, and the switch runs even when the pause guard is disabled. Missing
  battery data warns and leaves the hub running; the guard never treats an
  unknown reading as healthy. Its parser and policy live in
  `scripts/termux_battery.py`, and the switch hysteresis lives in
  `scripts/termux_charge.py`, so the shell launcher validates settings once and
  only consumes state snapshots.
  The no-root, no-wipe setup in
  `docs/TERMUX_HUB.md` covers F-Droid/Termux installation without a Google
  account, LAN and hotspot access, battery/always-on limits, and the checks
  that still need real-device testing.
- `offgrid training` is a configurable local training suite for selected
  software trees and this machine's hardware. It writes private setup and run
  reports, checks source inventory, Python syntax, optional tests, hardware,
  devices, model health and memory, and turns measured evidence into pending
  lessons through the existing review gate. `--accept-diagnostics` accepts only
  measured diagnostic lessons; model-written notes always wait for a human.
  Configured and detected test commands pass through the same shell policy as
  agent commands, so `ask`, `deny`, `--offline`, forbidden operations and
  destructive approvals apply to a saved setup. Setup loading reports malformed
  values instead of coercing them: non-boolean flags such as
  `"run_tests": "false"` are read as false with a warning, NUL-byte paths are
  skipped or reported rather than crashing diagnostics, a newer config version
  is refused, and config warnings now appear in reports and `training status`.
  Training state and reports are confined to the workspace: an absolute or
  escaping `session_dir`, a symlinked training directory, or a symlinked
  `config.json`, `runs/` or `history.json` under it is refused before anything
  is written. Config warnings are carried in each report's `config_warnings`
  field, saved report JSON and the status payload, not only as diagnostic
  checks. Long-running cycles stay bounded: reports are pruned to
  `keep_reports` (default 50), and each run reports how many old reports it
  removed. `history` and `status` reconcile a private index against the report
  files instead of every report, human `training status` shows the active
  `keep_reports` and `test_timeout`, and test output is streamed into a capped
  buffer with a configurable
  `test_timeout` that stops the command instead of buffering it all.
- Training reports now include a since-last-run comparison. `training status`,
  `training diagnose` and Studio separate required failures from optional
  warnings, show new and fixed checks and syntax locations, and compare test
  duration, file counts and lesson counts. Tests that did not run are
  distinguished from a missing duration, and unchanged values are shown as no
  change. Recognizable pytest and unittest failures are compared as individual
  test cases, and a last-healthy baseline is included when the previous run was
  unhealthy. Local alerts in the report, status and Studio flag new required
  failures and meaningful test-duration regressions; alerts are stored locally
  and are never sent off the machine.
- OffGrid Studio has a **Training** tab for the local training suite. It edits
  and saves the setup, runs one cycle under a dedicated lock, shows the last
  run's failed checks and the changes since the previous run, summarizes recent
  file and lesson counts, and lists pending `training:*` lessons with accept
  and reject actions. It reads and writes the same
  `.offgrid/training/config.json` and uses the same workspace confinement,
  command policy and reviewed-learning gate as the CLI.
- Full-bundle assembly stages now carry a sidecar lease that records their
  owner and marks cleanly interrupted builds as abandoned. Before a build
  checks free space, it reclaims bounded orphan stages: dead or abandoned
  stages are eligible immediately, unleased stages wait for a one-day age
  limit, and one cleanup pass removes at most 64 GiB. Stages referenced by a
  journal or owned by another live build are preserved.
- Recovery restore previews now include a stable plan ID, blockers and warnings,
  the planned safety snapshot, per-asset provenance, free-space estimates,
  latest-archive selection details, and platform/pyz diagnostics. Applying a
  restore with `--expect-plan` refuses when the destination or archive has
  changed since the preview, and unmanaged destinations now require explicit
  confirmation before replacement.
- Offline voice conversations: `offgrid chat --voice-chat` speaks each reply and
  records a microphone turn through Windows SAPI, a local OpenAI Whisper or
  whisper.cpp installation, or a custom `--stt-command`. The built-in paths
  keep audio in a private temporary directory, and no speech model is bundled.
  `--listen` enables microphone input without spoken replies, and `/voice`
  toggles it inside a chat.
- Site deployments now carry provenance. The staged bundle writes
  `public/deployment.json` with the source commit, portable artifact SHA-256,
  artifact size, release deploy ID and UTC timestamp; the production Worker
  serves it from an uncached `/version` endpoint. Staging, `/version` and
  `scripts/check_site_deployment.py` require the artifact size. The checker
  requires HEAD availability, then always downloads and hashes the ZIP.
- The site now publishes the portable ZIP under its SHA-256 as
  `offgrid-portable-<sha256>.zip` and serves that file with a short, bounded
  cache. `/offgrid-portable.zip` is an uncached compatibility redirect to the
  current digest-named file. The page's marked download buttons point at the
  digest-named file rendered with the page's displayed digest, so a page from
  before a deploy gets `410` from the origin instead of receiving a different
  build. The stable URL remains "latest" and is not covered by that page
  binding. A missing or ambiguous manifest, or a missing current ZIP, makes the
  page and stable link fail closed with `503`. The Worker uses HEAD for
  availability only and hashes GET bytes before serving them, so a correctly
  named but corrupt asset returns `503` instead of mismatched bytes. The
  post-deploy checker verifies the page digest and links, `SHA256SUMS`, the
  redirect target and the bounded cache; it requires the stable and artifact
  HEAD routes to succeed, then hashes the 5.1 MB ZIP against the signed digest
  and size. It does not use ETag or HEAD metadata as a byte proof. The Worker
  now emits one JSON log metric only when
  the page or stable redirect fails, and adds a safe `x-offgrid-reason` header
  to the 503 response. `scripts/alert_site_health.py` is a single post-deploy
  synthetic probe. It records page/stable GET and HEAD status, page/stable 503
  counts, and validator match/mismatch, including the artifact HEAD size and ZIP
  content type when the release publishes them. It checks that every page
  download link names the expected artifact, and reports a partial validator as
  `null` when a published check cannot complete. It exits non-zero on an alert.
  The probe and the signed checker now share one set of page digest, checksum,
  redirect, and artifact-size rules. Neither uses an ETag as a byte proof; the
  checker still hashes the ZIP.
  The `Post-deploy site health` workflow runs the probe from a successful
  deployment status or a `site-deployed` repository event, accepts only the
  production origin, requires a complete validator match, fails the CI job on
  an alert, and keeps the JSON evidence. It does not add multi-region
  monitoring.
- Added `scripts/benchmark_site_download.mjs`, a runnable benchmark for the
  portable ZIP's SHA-256 route. It records the archive size, median CPU,
  fastest and slowest samples, CPU budget and safety reserve. The default run
  takes 15 individual requests, so one noisy sample does not decide the
  release; it exits non-zero when the median loses the reserve. The default
  envelope is the Workers Free 10 ms budget with 2 ms reserved, so 8 ms is the
  ceiling. The recorded 7.85 ms edge sample is inside the hard budget but only
  0.15 ms under that ceiling. The Tests workflow runs the same gate on every
  push and uploads the JSON result as
  `offgrid-portable-download-benchmark-<run>-<attempt>` evidence. The release
  checklist helper runs the benchmark with `--archive` on the digest-named ZIP,
  prints `archive_bytes` and `measured_cpu_ms`, and exits with the benchmark
  status so a lost margin cannot be recorded as a pass.
- Signed portable releases: `offgrid-release.json` records the version, tag,
  creation time, artifact size and SHA-256, and the install-manifest digest;
  `offgrid-release.json.sig` is a detached Ed25519 signature over the exact
  manifest bytes. The key is pinned in `offgrid/release_keys.py` rather than
  fetched at verification time. `scripts/sign_release.py` signs a built zip and
  `scripts/verify_release.py` is the standalone checker; both are included in
  the portable bundle and the installation. The release workflow refuses to
  publish without `OFFGRID_RELEASE_KEY`, signs after the install manifest
  check, verifies the signature, and attaches both files. See
  `docs/RELEASE_CHECKLIST.md` for the one-time key setup.
- First-run setup no longer requires the 3B model download. It defaults to a
  pinned Qwen2.5-Coder 0.5B GGUF (about 0.4 GB), offers the 3B model as a
  choice, accepts an existing Ollama/LM Studio/OpenAI-compatible address on
  localhost, and can prepare Studio immediately with no model configured.
- The Studio Home tab now opens with three fixed safe-outcome recipes: freezer
  too warm, porch light at sunset, and leak sensor wet. Each card names the
  target home and entity, shows a plain-language preview, and can enable one
  bounded automation through Home Assistant's configuration API. The target is
  checked again when Enable is pressed so a stale card cannot silently use a
  different home. When more than one device can satisfy a recipe, its card asks
  for the target home and exact entity ID instead of silently choosing the
  first match, so duplicate friendly names across homes or within one home stay
  distinguishable. Each card shows the automation as **active**, **missing**,
  or **unverified**, with the time of the latest check. Loading the Home tab
  reconciles every fixed recipe against Home Assistant: a definite missing
  automation clears its local record so the card can be enabled again, while an
  unreachable or unreadable Home Assistant keeps the record and displays
  **unverified** instead of falsely claiming the automation is active. New
  automations carry an `OffGrid recipe: <id>` ownership marker, and enabling or
  removing one first checks that marker so a foreign automation with the same
  stable ID is never overwritten or deleted. Active recipe cards now have a
  **Remove** button that deletes only the owned automation and clears its local
  record; conflicts and unreachable homes leave both untouched. The MVP has no
  recipe editor or arbitrary automation surface; enabled cards are recorded
  privately and stable automation IDs prevent duplicates.
- Studio keyed access now uses a local sign-in page instead of a `?key=` URL, so
  the access key is not left in browser history or referrers. Browser sessions
  get a separate random HttpOnly, SameSite cookie with a 30-minute idle timeout,
  an 8-hour maximum, explicit **Log out** revocation, and per-client login rate
  limiting. The CLI can read the key from a private `--access-key-file` or
  prompt for it when binding a non-loopback interface; loopback Studio without
  a key and keyed LAN access keep working, and Bearer API clients are unchanged.
- A Windows launcher CI job executes the public `OffGrid.bat` with system
  Python removed, checks the missing-layout and private-runtime route messages,
  and stubs the bootstrap so it downloads neither a runtime nor model weights.
- Portable-release CI extracts the shipped zip on Linux, macOS and Windows,
  then runs the public launcher with Python removed from PATH. It downloads the
  private runtime, waits for the real setup page, and verifies it stops at the
  `needs-model` state without downloading the starter model.
- Bounded, process-local caches for expensive library and memory searches.
  Repeated identical queries skip the semantic scan; library changes are
  detected with a file-stat snapshot, memory writes clear recall/rejection
  entries, and the cache is never written to disk. See `docs/QUERY_CACHE.md`.
- Offline image optimization with `offgrid images compress`: PNG files are
  losslessly recompressed with the standard library, JPEG APPn/COM metadata can
  be removed with `--strip-metadata`, and writes are atomic and never overwrite
  by default. `--in-place` replaces originals deliberately; directory inputs
  are recursive and `--output` preserves relative paths. See `docs/IMAGES.md`.
- SQLite memory query indexes: composite status/created and
  status/kind/created indexes cover the review queue, recent listing and
  accepted-by-kind stats. Existing databases receive them during the normal
  migration; no manual command is needed. The memory store also reuses a
  bounded pool of four connections with WAL and a busy timeout; writes remain
  serialized while reads can overlap.
- Guided Home Assistant setup now has a dry-run preview before it saves
  anything. It lists the exact entities that would be added, their read-only or
  controllable access, the policy effect, and the files that would be written;
  nothing is enabled until the user confirms. Afterward, one click undoes the
  most recent guided connection, restoring the previous registry and removing
  its token. Undo refuses to overwrite a registry or token edited after the
  connection.
- Round-robin load balancing across multiple OpenAI-compatible model endpoints:
  `--endpoints URL[,URL...]`, repeatable `--endpoints` flags, the
  `endpoints` config field and `OFFGRID_ENDPOINTS`. Each model call starts at
  the next endpoint; a failed endpoint falls through to the others, and all
  endpoints failing is reported rather than hidden. Every endpoint keeps the
  existing loopback/`--allow-remote` guard, and the closing report shows the
  distribution. See `docs/LOAD_BALANCER.md`.
- Deep research with human-approved offline saves: `offgrid research "topic"
  --online` queries only the open-licensed Wikimedia APIs (Wikipedia, Wikibooks
  and Wikiversity), records the article URL, licence, revision id, retrieval
  time and SHA-256, and treats the result as source-verified rather than
  fact-checked. Nothing is saved by default; the terminal asks which results to
  keep, or `--save` names them explicitly. Agents use `research_query` and
  `research_save`; the save tool requires human confirmation. Saved notes land
  in `offgrid-library/research/`, remain searchable offline, and retain their
  attribution. `--offline` blocks the feature, and arbitrary URLs, scraped HTML
  and redirects are not supported. Successful research API responses are cached
  privately for one hour by default, with `--research-cache`,
  `--research-cache-ttl` and `--refresh-research` controls; failed responses are
  not cached. See `docs/RESEARCH.md`.
- The project site now uses Cloudflare's edge cache for the rendered page and
  its static assets, with a five-minute freshness window and a safe fallback
  when the cache is unavailable. The Worker isolate also keeps the last release
  digest in memory for five minutes, so a cache miss does not immediately go
  back to GitHub. No third-party CDN or client script was added.
- OffGrid Studio: `offgrid studio` serves one local browser app for the team,
  built from llama.cpp's MIT server web UI. It adds OffGrid branding, a live
  team/workspace panel, and an OpenAI-compatible endpoint that runs each chat
  message through the planner/coder/reviewer/tester team. The badge and Team
  panel use reduced-motion-aware loading skeletons until the roster request
  resolves. Studio search inputs update their text immediately but debounce the
  filter callback by 150 ms; clearing cancels the pending callback and Enter
  flushes it. The optional PDF.js worker is split into its own chunk and loaded
  only when a PDF is opened. Chat attachment thumbnails, PDF pages and inline
  tool images use native lazy loading and async decoding, while an opened
  full-size preview stays eager. The non-critical Studio badge and site copy
  scripts are deferred with low fetch priority. Static files are held in a process-local server
  cache with ETags, so repeat loads can return `304 Not Modified` without
  rereading the bundle. The conversation sidebar shows the newest 20 chats and
  reveals older ones in batches, keeping the active chat visible. The team
  badge and panel poll every 30 seconds but only touch the DOM when the roster,
  summary, or status actually changes. Hand-written Studio and website CSS and
  JavaScript are served from minified `.min` assets; readable sources are kept
  beside them. JSON API
  responses are gzip-compressed when the client accepts it, and gzip request
  bodies are accepted with the same 1 MB decompressed-size limit. Local-only by
  default; `--access-key` is required
  before binding to a non-loopback interface. The UI bundle and its MIT licence are in
  `offgrid/web/`.
- Flipper Zero signal support when suitable hardware is connected over USB
  serial: `offgrid signals status|info|read|scan|ir-send` and the agent tools
  `signals_status`, `signal_read`, `signal_scan` and `signal_send_ir`. RFID, NFC,
  iButton, IR receive and Sub-GHz receive are read-only; IR transmit is the only
  write, is `read-only` by default, requires the `ask`/`auto` signal policy and
  is audited before it is sent. Sub-GHz transmit, replay, cloning, emulation,
  BadUSB, GPIO writes and arbitrary Flipper commands are deliberately absent.
  Linux/macOS only; see `docs/SIGNALS.md`.
- Local device control: `.offgrid/devices.json` declares typed sensors, gauges,
  lights, relays and thermostats for Home Assistant, direct HTTP JSON or Modbus
  TCP, plus a simulator for tests. Agents gain `devices_list`, `device_read`,
  `device_diagnose` and `device_set` tools; `offgrid devices` provides the same
  operations from the CLI. Writes are read-only by default, require declared
  safe ranges, gate dangerous points, refuse public hosts and are audited
  before they are sent. See `docs/DEVICES.md` for the safety rules.

### Fixed

- On Python versions whose argparse closes an open positional after an option,
  mixed CLI positionals still work, and `--` keeps dash-leading and literal
  `--` values as positional data.
- The post-deploy site health probe now reads the artifact size from a header-only GET when the edge omits `Content-Length` on the HEAD response, so a healthy deployment is not reported as an incomplete validator. A failed fallback GET is reported as an artifact alert.
- Field-pack installs now use OS file locks instead of a timestamped lock file, so a crashed install cannot leave a stale lock or race a new install.
- The Studio recall and guides browser tests wait for the deferred Studio
  script to finish loading before they click a panel button, so a fast page
  parse cannot race the click handler.
- The release workflow repackages the reproducible stored portable ZIP with
  deflate before signing, so the published asset and the site bundle are the
  same file and fit the 10 MiB site upload limit.
- The Termux watchpet script again uses its documented
  `scripts/termux_watchpet.sh` path, so the launcher tests and docs match.
- Secret-scan allowlists now name the rewritten commits that contain only the
  fake test credentials, including the RV hub security-check fixture.
- The public portable download and site bundle are rebuilt from the current
  tree with the generic principal, not an older pre-cleanup archive.
- In fleet mode, a peer that fails a chat is skipped for 30 seconds, not only
  one that fails its status check. The phone reply now names the peer that did
  not answer, the hub page says when no peer is registered, and `--status`
  checks and lists the registered peers. The hub reads the peer list at start,
  so restart it after `offgrid fleet scan`.
- The Termux voice helper adds the private virtual environment's
  `sherpa_onnx/lib` folder to `LD_LIBRARY_PATH`. A real Android wheel can load
  `libonnxruntime.so` from that folder, so local speech and wake do not fail
  with a missing native library. The setup script still uses the newly created
  environment for its checks.
- `offgrid doctor` probes the OffGrid-managed model ports 8089-8092 in addition
  to the usual local servers. A hub model on one of those ports is found while
  the normal `8080` endpoint stays the default.
- The hosted portable-download CPU benchmark is now advisory: a slow shared
  runner, or a missing result file, does not fail the branch. The benchmark
  step stops after 12 minutes on the hosted fallback. The target runner keeps
  the blocking 10 ms budget gate (8 ms ceiling).
- The Windows launcher now hashes the downloaded Python runtime with .NET
  instead of `Get-FileHash`. A PowerShell 7 parent can leave a module path
  that stops the cmdlet from loading; the launcher reports the hashing error
  instead of calling a valid archive corrupt.
- A Studio shortcut or bookmark that opens `/login` now continues into Studio
  when the browser already holds a session. The session cookie is
  `SameSite=Lax` rather than `Strict` because an Android browser does not send
  a `Strict` cookie when a home-screen shortcut starts the page, so the key was
  requested again after the first sign-in.
- The Termux phone hub now keeps the Studio sign-in across a Studio restart, so
  a battery pause or a hub restart does not ask for the access key again. The
  browser cookie is renewed when Studio opens, so a session that is used is not
  cut at the browser's 400-day cookie limit. A hub that should stay signed in
  can start with `OFFGRID_HUB_SESSION_IDLE_SECONDS` and
  `OFFGRID_HUB_SESSION_TTL_SECONDS` set to 315360000; the defaults stay 7 days
  without use and 30 days in total. `--stay-signed-in` saves the ten-year limits
  in a private `session-limits` file, so a later manual start from a new Termux
  session and the boot hook keep the long sign-in. The private session file
  stores only hashed tokens. The `--status` output now shows the saved limits,
  or the defaults.
- A fresh Termux install now upgrades its old `libc++` package before using
  `llama-cpp`. The native `llama-server` otherwise fails with a missing C++
  symbol even though its package is installed. `termux_setup.sh` checks that
  the engine actually starts and gives a clear repair command if it does not.
- Portable ZIPs now normalize `.sh` and `.command` files to LF line endings.
  A build from a Windows checkout previously shipped CRLF scripts, which
  Android's shell rejected with `set: Illegal option -`. The repository now
  also declares LF for shell launchers.
- The shell and Windows launchers now pass the model server they start to
  Studio as `OFFGRID_ENDPOINT`. Studio previously fell back to port 8080 while
  the bundled model listened on 8089, so the first chat failed with connection
  refused on a correctly loaded phone model. An explicitly set endpoint still
  takes priority.
- Studio sign-in ignores whitespace around the access key, so a key copied from
  a terminal with a trailing newline is accepted instead of rejected.
- The post-deploy site check now verifies `offgrid-release.json` and its
  detached Ed25519 signature against the public key pinned in
  `offgrid/release_keys.py`, verifies the staged ZIP's bytes and install
  manifest against that signed record, and requires the deployment record from
  the bundle's verified assets directory to carry the signed manifest's
  artifact digest before it contacts production.
  A bundle whose ZIP, checksum and provenance agree with each other but were
  not signed by the release key can no longer pass.
- The site page and `SHA256SUMS` are served uncached, and the page resolves the
  digest on every render. Previously a cached page could keep showing the
  previous release's digest while the stable download link already served the
  new file, so the advertised digest and the bytes could disagree for several
  minutes after a deploy. Static assets keep their five-minute cache and the
  digest-named ZIP uses a short cache that is not immutable.
- The full-bundle builder now refuses to commit a staged build when a requested
  model or runtime is missing, leaving an existing destination untouched instead
  of replacing it with a partial bundle.
- Full-bundle builds now run one strict staged-tree verification pass that hashes
  every app file, runtime and model, and rejects unexpected files before the
  destination is touched. The resulting report is reused by the transaction so
  large assets are not hashed again during the commit.
- First-run setup now takes an operating-system lock scoped to the OffGrid
  folder, so a second setup window cannot download or replace the engine and
  runtime underneath the first. The installed llama.cpp runtime also carries
  a fingerprint of the release and binary it was installed from; an unmarked
  or altered runtime is treated as incomplete and reinstalled instead of being
  started.
- Studio now matches Host headers for scoped IPv6 bind addresses by
  normalizing the RFC 6874 `%25` zone separator only for IPv6. IPv4
  authorities such as `127.0.0.1%00` are still refused.
- Studio now rejects non-loopback clients when no access key is configured,
  even if they spoof a loopback `Host` header. CLI startup now accepts a private
  key file or an interactive prompt for a non-loopback bind.
- Guided Home Assistant token files are resolved and rechecked inside the
  workspace before status, read, write or undo. A symlinked `.offgrid` directory
  or token file that escapes the workspace is refused before credentials are
  read or written.
- The website quickstart no longer forces horizontal scrolling on narrow
  phones; its grid can shrink, code blocks scroll inside their cards, and the
  hero glow is contained at 320 px.
- A failed release-digest lookup is no longer cached as a page. The next
  request retries GitHub, and versioned Worker cache keys bypass old fallback
  entries left by earlier deployments.
- Memory review and sync import now batch SQLite reads and writes instead of
  issuing several queries per lesson. Accept, reject, forgive and bulk import
  stay within a small, bounded number of statements even when hundreds of rows
  are involved.

## [0.1.0] - 2026-11-08

### Added

- A workspace roster: `.offgrid/agents.json` (or `agents_file` in
  `.offgrid.json`) can add any number of custom agents, each with its own title,
  prompt, tool allowlist and turn budget. `"like": "coder"` clones a built-in
  role for another worker. The planner is shown the extra agents and can assign
  steps to them; `offgrid agents` lists the merged roster and reports entries it
  refused. Built-in roles, the reviewer, testing and the honesty rules are
  unchanged.
- `scripts/apply_tests_ruleset.py`: idempotently applies (or updates) the `Tests`
  ruleset that requires every Tests job on the default branch. Run it once the
  repository's GitHub plan supports rulesets for private repositories; supports
  `--dry-run` and derives `OWNER/REPO` from the origin remote.
- The test suite enforces the site upload budget for every file under
  `public/`, not only the portable ZIP. Each file and the whole tree must fit
  the per-file and total limits the staging script applies, so a large future
  asset fails in CI before a deploy instead of during one.
- `scripts/check_tests_ruleset.py`: a read-only live check that compares the
  `Tests` ruleset GitHub actually enforces with the apply script's
  `REQUIRED_CHECKS`. The offline test suite keeps that list aligned with the
  job names in `.github/workflows/tests.yml`. It exits non-zero on a missing,
  inactive, non-strict or wrongly targeted ruleset, or on a missing or
  unexpected required check. Administration read access is enough; applying
  changes stays with the apply script.
- `offgrid sync peers list|add|remove`: manage sync peers from the CLI without
  hand-editing JSON. Add and remove accept one or more URLs in one command,
  check every URL before touching the config, and merge or remove the batch in
  a single write, preserving unrelated settings. Remove reports peers that were
  not configured and exits 1; list uses the same config file.
- `offgrid sync status` now reports the managed peer config path and validates
  each configured URL, flagging plain HTTP unless explicitly allowed and
  surfacing an unreadable config without failing the default status command.
  `--strict` exits 1 when any configured peer is invalid or the peer config
  cannot be read, for scripts and timers.
- The principal and household are configurable. `principal`, `household`,
  `OFFGRID_PRINCIPAL`, and `OFFGRID_HOUSEHOLD` set the person and household the
  rules protect first; the default principal is the local user with no preset
  household, and the optional local caretaker remains second in the order. A
  regression test covers file, environment, direct-config, prompt, posture, and
  continuity-kit paths.
- Opt-in `offgrid sync schedule`: repeats the accepted-only push/pull exchange on
  an interval, or once with `--once` for cron/systemd. Every pass refuses to run
  when networking is denied or `--offline` is set, and each push, pull and
  scheduled pass is recorded in `.offgrid/sync.jsonl` without lesson text or the
  token.
- A public, read-only CI status badge served by a small Sites Worker and D1
  database. The Tests workflow publishes the latest `main` result without
  exposing a GitHub token, so the badge works without a GitHub sign-in.
- The Tests workflow also runs once a week on `main`, so a broken download or a
  transient outage in the secret-scan setup surfaces without waiting for the
  next push.
- The CI badge reports `stale` once its published result is more than a week
  old, instead of showing a result that no longer reflects `main`; the status
  page says so too and `status.json` exposes the flag. `ci-badge/worker.test.js`
  covers that rule through the worker's own `fetch` handler, and the Tests
  workflow runs it with Node's built-in runner so a regression that kept a
  week-old result looking green fails CI. The same file covers the publish
  endpoint: a missing or wrong token is refused, a malformed body never reaches
  D1, and an older run cannot overwrite a newer result. Those write tests run
  against real in-memory SQLite through Node's built-in driver, so the upsert
  and its ordering guard are evaluated by SQL rather than by a JavaScript
  stand-in, and the workflow pins Node 24 for that module.
- The website's download button serves `offgrid-portable.zip` from the latest
  GitHub release: source plus macOS, Linux and Windows launchers, so setup needs
  no second download. A launcher opens a terminal, runs `offgrid setup`, and
  starts the chat when a model server answers; nothing is installed system-wide
  and an old or missing Python is reported instead of failing later.
- `.github/workflows/release.yml`: pushing a `v*` tag builds that archive with
  `offgrid distribute --build`, verifies it with `unzip -t` and the presence of
  executable launchers, and attaches it to the release. The tag must match
  `__version__` in `offgrid/__init__.py`, the only place the version is written:
  `scripts/check_release_version.py` fails the run before it builds anything
  when the two disagree, so a release cannot be labelled with a stale version.
  The release notes are that version's `CHANGELOG.md` section, read by
  `scripts/changelog_notes.py`, so the release page and the changelog say the
  same thing and a version with no section is refused instead of published
  with empty notes. Each release also attaches `SHA256SUMS`, the `sha256sum`
  line for that archive, so a download can be checked with
  `sha256sum -c SHA256SUMS` before it is run. The website reads that file when
  it serves the page and shows the digest next to the download button with the
  command to check it, so the page and the published archive cannot disagree.
  The page and the README also give a PowerShell one-liner that reads the
  expected digest out of `SHA256SUMS` and throws on a mismatch, so a Windows
  download fails loudly instead of being compared by eye; Windows has no
  `sha256sum`. A **Copy** button beside the digest puts it on the clipboard from
  one small same-origin script (the page's CSP allows that one file and no
  inline code), and selects the digest when the clipboard API is unavailable.
- `offgrid setup`: a guided first run that checks the interpreter and platform,
  finds a local model server or explains the two free ways to start one, and
  offers the desktop shortcut. `--no-input` never prompts, `--json` is
  machine-readable, and it exits 1 until a model server answers. Starting the
  chat with no server answering offers the same check before giving up.
- Desktop shortcut installers: `offgrid desktop install` writes a native
  `OffGrid.desktop` entry on Linux, a double-clickable `OffGrid.command` on
  macOS, or an `OffGrid.lnk` on Windows. `offgrid desktop path` and
  `offgrid desktop remove` inspect and clean up the shortcut.
- Clear top-level launchers (`OffGrid.command`, `OffGrid.bat`, `OffGrid.sh`)
  that start interactive chat when double-clicked and are included in source
  checkouts, installed wheels, portable zips, and full USB bundles.
  `offgrid-launch` is the installed-command equivalent.
- `offgrid maintain`: a server-safe self-debug and maintenance loop. It checks
  workspace, private state, request files, model health and free disk; repairs
  state permissions; prunes only old terminal self-improvement requests while
  preserving pending, applied and rollback-failed ones; and can prepare one
  pending improvement per pass with `--improve`. Supports `--once --json` for
  cron or systemd timers and never applies code without approval.
- Gated self-improvement: `offgrid improve` stages a model-written proposal in
  a private copy, requires explicit approval before touching the live tree,
  snapshots every affected file, automatically rolls back failed verification,
  and supports `restore`/`undo`. `chat --improve-when-idle` only creates pending
  requests after a quiet period.
- `offgrid improve terminal`: an interactive, offline-first terminal for
  vibe-coding improvements. It keeps a multi-turn conversation in one private
  staging copy; `/done` creates the pending request, prints the diff, and
  requires explicit approval before applying, while `/cancel` discards it;
  `/show`, `/approve`, `/reject`, `/restore`, and `/quit` are built in.
- Offline `--speak` for `run` and `chat`: final reports are read aloud through
  macOS `say`, Windows SAPI, or Linux `espeak-ng`/`espeak`/`festival`, with
  `--voice`, `OFFGRID_SPEAK`, and `OFFGRID_VOICE` support. No account, network,
  or extra Python dependency; microphone input is not included.
- A real `35b` full-bundle option: Qwen3.6-35B-A3B Q4_K_M from `ggml-org`, about
  20.5 GB, with a pinned SHA-256 and Apache-2.0 licensing. `7b` remains the
  default.
- A `12b` full-bundle option: JetBrains Mellum2.1-12B-A2.5B-Thinking Q4_K_M,
  about 8.1 GB, with a pinned SHA-256 and Apache-2.0 licensing. It is a 12B
  mixture-of-experts model with only ~2.5B active parameters, tuned for
  agentic coding, so a 16 GB laptop or a 12 GB GPU gets long tool-using runs
  without a data-centre card. The builder warns below 15 GB of RAM and
  recommends 16 GB; `7b` remains the default.
- An opt-in `80b` full-bundle option: Qwen3-Next-80B-A3B-Instruct Q4_K_M from
  `Qwen`, about 48.4 GB, with a pinned SHA-256 and Apache-2.0 licensing. The
  wizard warns below 64 GB RAM, and both the wizard and direct builder check
  free space before downloading.
- `offgrid distribute --check-drive PATH --bundle BUNDLE`: verifies exFAT,
  write access, free space with a 1 GB margin, and every bundled GGUF against
  its pinned SHA-256 before copying. The `--to` path and the interactive
  wizard's install option run the same check for mounted device roots; both
  also install a full-bundle directory as well as a portable zip or pyz.
- `offgrid demo`: the full planner/coder/tester/reviewer/lead pipeline against a
  packaged scripted model, with no downloads, model weights, account, or
  internet.
- `offgrid protect --restore PATH`: verify a backup's manifest and optional
  HMAC-SHA256 signature, then restore the continuity kit and model. `--out`,
  `--model-out`, and `--force` control the destination.
- `offgrid-setup-usb` console entry point and wheel data files, so an installed
  `offgrid distribute --build` produces a complete portable bundle instead of
  silently omitting launchers, scripts, README, and licence.
- SHA-256 verification for every full-bundle model download.
- Owner-only permissions for local state directories and files, plus a
  continuity kit written with private permissions.
- `SECURITY.md`, `CONTRIBUTING.md`, troubleshooting and release-check
  documentation, and CI coverage for pull requests, installed-wheel bundles,
  Windows, and macOS.
- A tag-triggered release workflow that builds and checksums artifacts without
  publishing them.

### Changed

- `pyproject.toml` now has a single source of truth for the version, project
  URLs and classifiers, a development extra, and package data files.
- Fleet `serve` now warns that peer traffic is cleartext HTTP with a bearer
  token and is suitable only for a trusted private LAN.
- README install, model, backup/restore, demo, and troubleshooting guidance is
  updated for the new options.

### Security

- Model fixtures are checked against pinned hashes and deleted on mismatch.
- Portable bundle builders fail loudly when installation assets are missing.
- Local memory, session logs, watch baselines, security history, and hardware
  cache are created under a private `.offgrid` directory.
