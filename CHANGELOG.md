# Changelog

All notable changes to OffGrid are recorded here.

## [Unreleased]

### Added

- The Command Center **Control** view now opens on the approved bright-first **system web**: a home hub with Power, Water, Warmth, Security and Learning nodes that expand details in place with no overlapping nodes, labels or spokes at any width, plus a **Full Dashboard** mode with real-unit charts for solar vs load, 24-hour battery volts and state of charge, water tank level with 7-day use, and temperature trends. Temperature and propane stay separate readings and are never merged into one percentage. Scout guides every view, state, alert, error and empty state with the repo character assets and an animated dock, the theme follows the system light/dark setting with per-system colors, and the house arm/disarm state stays in sync with the phone companion through shared `.offgrid/house-state.json` (`GET /api/house`, `GET /api/house/dashboard`, `POST /api/house/armed`). See [docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md).
- Drone repeater follow-ups extend `offgrid drone-repeater` and `offgrid field-alerts` while staying simulation only: `launch-confirm` now requires seven named preflight checks (plan and limits, measured wind and gust, airspace, people and drop zone, payload and mount secure, battery level, failsafe set), stores checked items in each run, expires confirmations after 15 minutes and makes them stale after new weather or wind data (`weather`); `plan-set` takes owner-set wind, hover and battery uncertainty ranges, runs report best, expected and worst return energy and refuse when worst-case return lands below reserve, and `--wind-direction` or separate outbound/return wind set the return-leg headwind; `drop-zone` records canopy height, clear radius, people, animals, power lines, roads, water and landowner permission, warning on missing records and refusing release when not clear; read-only `limits` shows highest safe wind, lowest battery and longest hover without writing runs or using confirmation; `site-survey` records tree or mast health, access, owner permission, hazards and hashed private photo copies before `plan-set`, which warns when no survey exists; `field-alerts` shows open drone retrieval markers, drones landed away from launch and overdue or missed check-ins with last-heard age and stale flag; the printable and phone Field checklists add a drone repeater flight and Part 107 quick list; read-only `range` gives a labelled rough mesh range estimate from mount height, antenna height, node power, radio preset and terrain penalty, not a coverage promise; `privacy` reviews unencrypted state file readability by other local accounts and retention, `archive` archives or clears old runs only with `--confirmed yes`, and summary outputs redact site labels; and optional `--air-temp-c` applies a labelled conservative cold-weather battery penalty with a warning. Tests in `tests/test_field_drone_repeater.py`, `tests/test_field_alerts.py`, `tests/test_field_mode.py`, `tests/test_translate.py` and `tests/test_control_packets.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- The Learning Center **Language lab** now delivers the consolidated language scope: all 18 languages are optional packs in setup step one (plain language labels, no core language, saved in `.offgrid/language-choice.json`) and in the lab pack manager; setup step one language choice sets the UI language, default base language and offered packs; removal never deletes progress in `learning.json` and reinstall restores it. Every pack opens with **Life First** (medical, water/power, travel/safety, food, people, region; profile keywords reorder matched blocks and phrases, missing topics are reported as gaps, otherwise off-grid/travel defaults) and an emergency-first **role-play scenario library** (Emergency 5/3, Travel 6/3, Daily and Casual locked with reasons; learner plays their own side with Scout scenario costumes). Depth tiers now cover Tier 1 survival (shipped for all packs: 33 phrases for Spanish and English, 12 for 16 starter packs), Tier 2 vocabulary/sentence building, Tier 3 grammar/conversation and Tier 4 dialogues/listening/free-form schema; the lab reports tiers reached, counts and what is missing for the next tier honestly (Tier 1 only today). English is a learnable pack and the lab is built on base → target language pairs (Spanish→English and English→Spanish real for all 33 phrases; 274 real, 32 partial, 0 architecture-only among all 18 installed packs, with partial and architecture-only reported honestly; a base equal to the target is reported as `self-pair` with 0 usable phrases and another installed base is chosen instead). Scenario scripts exist in English and Spanish; other base languages show the English non-player line with an honest fallback note and correct language tag. Scout guides every Language lab screen and the Learn mission path with the full pose/expression/costume set, base-language instruction, target-language mirrored echo, warm feedback and no streak guilt. Voice playback, speech recognition and model translation stay unverified on a real phone for every language. Setup text has 92 Spanish strings plus 648 Command Center strings (740 total, counted from the dictionary files at runtime) and other languages fall back to English honestly. Routes add `GET/POST /api/language-choice` and base/scenario fields on language routes. See [docs/LANGUAGE_REPORT.md](docs/LANGUAGE_REPORT.md) and [docs/LEARNING_CENTER.md](docs/LEARNING_CENTER.md).
- The Learning Center **Language lab** now shows **Scout** with approved WebP character art stored in `offgrid/web/assets/characters/scout/` (fixed-eyes master plus teacher, thumbs-up, confused and celebrating lesson states, and the full pose, costume, caricature and expression set) and `offgrid/web/assets/characters/pete/` for Pistol Pete (portrait, Pete and Scout, and the laughing face reference). These files are the canonical set for the Command Center, phone companion and panic UI. The Command Center serves `/assets/characters/...` read-only from `offgrid/web/assets/`, the Language lab uses the real Scout files with no placeholder fallback, and wheel package data includes both asset folders. Tests are in `tests/test_control_web_assets.py`. See [docs/LEARNING_CENTER.md](docs/LEARNING_CENTER.md).
- The Learning Center **Language lab** now ships each non-Spanish language as a separate optional **language pack** (`language-packs/*.json`, format `offgrid.language-pack/1`): data + registration, not new code. The first-run setup page has a Language packs picker, and the Learn panel has a pack manager to add or remove packs later without reinstalling anything. Each pack shows its size in plain language (for example "about 2 KB") before install; installing copies only `<workspace>/.offgrid/language-packs/<code>.json`, removing deletes only that file and keeps progress in `.offgrid/command-center/learning.json` keyed per language, and reinstalling restores progress and the active lesson. Pack files carry three depth tiers: Tier 1 survival phrases (shipped for all 16 languages), Tier 2 everyday vocabulary and sentence building, and Tier 3 grammar and conversation practice (schema present and honestly empty for now; no language has verified Tier 2 or Tier 3 material yet). Routes are `GET/POST /api/language-packs`; the base install registers only Spanish until packs are installed. Portable and full bundles carry the pack files as separate optional data. Tests are in `tests/test_language_course.py` and `tests/test_easy.py`. See [docs/LEARNING_CENTER.md](docs/LEARNING_CENTER.md).
- The Learning Center **Language lab** now covers 17 languages. Spanish keeps the full 33-phrase human-written emergency phrasebook, and 16 new starter courses land in this order: Mandarin Chinese (`zh`), Hindi (`hi`), French (`fr`), Arabic (`ar`), Bengali (`bn`), Portuguese (`pt`), Russian (`ru`), German (`de`), Japanese (`ja`), Italian (`it`), Korean (`ko`), Turkish (`tr`), Vietnamese (`vi`), Indonesian (`id`), Urdu (`ur`) and Polish (`pl`). Each new language has 12 dictionary-checked starter phrases (3 in each mastery group: Emergency help, Medical, Travel essentials, Safety) stored offline as separate optional language pack data files in `language-packs/` (see the language packs bullet above); the 21 missing phrasebook phrases per language are reported as an honest coverage gap. Progress stays in `learning.json` under `state["language"]`, with one course per language under `courses`, auto-migration of the older single-course Spanish state, and shared XP, streak, review and reset logic. A Course selector switches languages; Arabic and Urdu render right-to-left (`dir="rtl"`) in phrase rows and drills. Honesty flags are per language: Spanish reading and writing keep `verified_on_phone: true` from the earlier phone test, all drills in the 16 new languages stay `false`, and voice playback, speech recognition and model translation stay `unverified-roadmap` in every language. Routes are `GET /api/language?lang=<code>` and `POST /api/language/start` with `language`; tests are in `tests/test_language_course.py`. See [docs/LEARNING_CENTER.md](docs/LEARNING_CENTER.md).
- The Learning Center **Language lab** adds offline Spanish phrase drills built on the 33-phrase human-written emergency phrasebook (reviewed 2026-12-30). It adds short daily lessons (up to 6 phrases), reading, writing, listening-style and speaking-style drills, spaced repetition, phrase mastery grouped as Emergency help, Medical, Travel essentials and Safety, and reuses the shared Learning Center XP, streak, review scheduler and local `learning.json` store. Every phrase fits in a 200 UTF-8 byte mesh text, and writing answers over that limit are refused. Reading and writing work fully offline; listening uses the local voice helper or the phrasebook pronunciation guide; speaking is a self-check. Spanish voice and speech recognition are not verified on phone hardware in this round. The panel labels have Spanish entries in the Control Center catalog. Routes are `GET /api/language`, `POST /api/language/start` and `POST /api/language/answer`; reset, delete and export use the existing Learning Center controls. Tests are in `tests/test_language_course.py`; the Windows test decode bug from the translation round is also fixed. See [docs/LEARNING_CENTER.md](docs/LEARNING_CENTER.md).
- Offline translation and Spanish localization add no cloud, account, API key or telemetry. The Studio **Translate** panel and `offgrid translate [status|languages|phrasebook|text|mesh|proof]` translate English and Spanish text with the local model and report whether the language is verified on this device. Mesh text mode enforces a 200 UTF-8 byte limit on input and output; it is message formatting only and OffGrid has no radio transport. The human-written emergency phrasebook has 33 English/Spanish phrases in six categories. The Phone Field page gets a language selector with complete Spanish labels, all 4 emergency cards, the 5 base checklists (the 4 later safety checklists stay in English) and the phrasebook; Spanish read-aloud uses the browser voice or the local voice helper. Voice-to-voice translation chains local transcription, local translation and local speech through the loopback phone helper, with an honest browser fallback. The optional Spanish Piper reply voice (`piper-es-es-davefx-medium-int8`, archive SHA-256 `8bb8ac1cefb727caec9bd9c6c3185c673c8b42c53bd29bb25d5a7715dac37125`) installs into its own folder with `sh scripts/termux_voice_setup.sh --install --tts-model-es`, and `/tts` accepts `lang`. Voice-to-voice goes through the phone hub: authenticated `/v1/offgrid/translate/transcribe` and `/v1/offgrid/translate/speech` relay to the loopback voice helper. A language is marked verified only when a saved proof for this device passes model size (2.5 GB limit), average speed (8 s limit) and all 8 accuracy spot-checks. The proof requires a real local model file and records its size and SHA-256; a self-reported size is not accepted. The proof is bound to the workspace device id and platform. **No model proof, Spanish voice check or voice test has run on phone hardware in this round**, so model translation and Spanish voice stay unverified on a phone and the UI says so. Spanish Field and phrasebook text is human-written and not a model claim. Added offline **English / Español** selectors and human-written Spanish catalogs for the Studio core shell, Translate and Voice panels, sign-in and loading pages, Phone Home, AR Field and Command Center core navigation and first-run setup labels; long help text, deep tool panels, live server messages, chat replies, Learning Center and Library content remain English and are listed as gaps with coverage reported as partial. Device and component data are not observed or translated. Status payloads mark unverified items as roadmap (`es-model-phone-proof`, `es-phone-voice`, `voice-to-voice-phone`, `ui-spanish-remaining`), and proofs now record p50, p95 and maximum latency against the 8.0 second budget. `offgrid translate phrasebook --verify` calls the real lookup, read-aloud and search paths for 7 checks on each of the 33 phrases (231 checks). Tests cover offline socket-blocked paths, fake loopback hub relays, phrasebook checks, proof gates, localization catalogs and web assets in `tests/test_translate.py`. See [docs/TRANSLATION.md](docs/TRANSLATION.md).
- Drone repeater safety round extends `offgrid drone-repeater`, still simulation only, with the four safety parts that were missing: plans now carry a geofence radius around launch (default distance plus 100 m, refused when the site would not stay inside), a simulated `geofence` fault holds the drone at the boundary and starts the failsafe, and runs record `geofence_m`, `within_geofence` and enforcement flags; every failsafe records an explicit `return_to_home` or `land_in_place` decision with its reason, battery, reserve and return energy, and a landing away from launch writes a retrieval marker (`markers`, `marker-resolve --marker ID --confirmed yes`, `open_marker_count`, cap 500); `simulate` and `retrieve` refuse without a fresh recorded human launch confirmation from `launch-confirm --for deploy|retrieve --confirmed yes`, each attempt consumes it (including a no-go, a failsafe or a refused full-marker attempt), a new plan clears it, retrieve confirmations bind to the target deployment run's plan snapshot, and runs store it, so the simulation never launches, moves, pursues, follows or tracks on its own; and `part-107` gives a local guidance wizard, not legal advice or flight approval, covering business use even under 250 g (sub-250 g does not avoid Part 107 for business, and every Part 107 drone must be registered), remote pilot certificate, registration, TRUST, Remote ID, controlled airspace authorization, 400 ft, 100 mph, 3 statute mile visibility, cloud clearance, operations over people, night lighting, waivers, the 55 lb small UAS limit and the 14 CFR 107.23(b) drop rule. Three official sources are added (FAA Part 107 regulations, FAA drone registration and eCFR 14 CFR 107.23); state stays local, corrupt and malformed state is preserved, text limits refuse instead of trimming, caps refuse instead of deleting, and the action log omits site labels and notes. Tests in `tests/test_field_drone_repeater.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Drone repeater deployment simulation adds `offgrid drone-repeater`, a local, simulation-only planner and what-if runner with no account, API key, telemetry, cloud call, upload, price, checkout, hardware control, radio, GPS receiver or network use. It owns, flies and controls no drone and releases no payload: `plan-set` saves a treetop or mast site, Meshtastic or MeshCore node, altitude, wind and gust limits, battery reserve and low-battery threshold, failsafe action, landmarks, mesh relays and non-GPS navigation fallbacks, refusing a GPS-only plan; `simulate` runs takeoff, outbound cruise, hover and release, return and landing with wind and battery no-go limits and fault injection for link loss, low battery, gust and GPS loss; `gps-loss` picks optical-flow, landmark or mesh fallbacks by altitude, wind, landmarks, relays and range, and auto-lands when none works; `checkin` records a simulated mesh check-in; `retrieve` simulates a second flight and counts the node as returned only when it actually comes back to launch; `runs`, `status`, `safety` and `sources` report honestly with `simulation_only: true`, `real_drone_flown: false` and `gps_only_navigation_allowed: false`. State stays local, corrupt and malformed state is preserved, text limits refuse instead of trimming, caps refuse instead of deleting, and the action log omits site labels and notes. Tests in `tests/test_field_drone_repeater.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-eight household and community field tools add ten local-first, offline tools with no accounts, API keys, telemetry, cloud calls, uploads, prices, checkout, hardware control or silent deletions: `offgrid compost-brain` (consent-based local pile log, owner observations and simple compost rules of thumb with no sensor, lab test, guaranteed recipe or safe-use claim, and refusals for meat, bones, grease, dairy, pet waste, diseased plants, seeded weeds, charcoal or coal ash and treated or pressed wood); `offgrid rain-barrels` (consent-based shared barrel network with owner readings, available-water estimate, screen, mosquito and overflow warnings, non-potable stop lines and no drinking-water approval or hardware control); `offgrid fence-line` (local fence lines and inspections with downed-wire, wildlife, electric and lightning stop lines, latest-inspection line status and refusal of addresses, coordinates and contact details); `offgrid herb-garden` (consent-based beds, plants and plan with no medical advice, diagnosis, dosage, preparation recipe or treatment instruction and refusals for dosage or medical-claim wording); `offgrid load-secure` (owner-entered load weight, tiedown count, working load limit, edge protection and tiedown damage checks with warnings and no legal or engineering approval); `offgrid bulletin` (consent-based local notices, withdrawal, contact privacy refusals and printable plain-text or escaped HTML copies with no publishing, sending or file overwrite); `offgrid battery-commons` (shared power tool battery and loan log, stop lines for damaged, swollen, hot, wet or modified batteries, no charger or battery control and no smoke-alarm replacement); `offgrid smoke-guardian` (consent-based household smoke plan and owner-entered AQI and symptom notebook with local advice, no live feed, location lookup or medical diagnosis); `offgrid skill-tree` (consent-based skill nodes, statuses and prerequisite links, text tree, unlocked and blocked lists, prerequisite-cycle refusal and no training or certification claim); and `offgrid pen-pal` (consent-based pen pal and letter notebook, on-demand letter bodies, contact privacy refusals, printable plain-text or escaped HTML copies with no sending, matching or file overwrite). All ten require explicit revocable consent, preserve corrupt, wrong-version or malformed state, refuse overlong text and caps without trimming, keep hidden records instead of deleting them, and share strict consent and privacy helpers in `offgrid/field_r8common.py`. Shared verified sources add 13 official records from EPA, CDC, Ready.gov, AirNow, CPSC, FMCSA, NCCIH, FTC and Poison Help. Tests in `tests/test_field_round8_tools.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-thirteen field tools add ten local-first, offline tools with no accounts, API keys, telemetry, cloud calls, uploads, prices, checkout, hardware control or silent deletions: `offgrid well-guardian` (consent-based well profiles, owner checks and water-test records with open/acknowledged alerts and electrical and water stop lines, no hardware control and no repair procedure); `offgrid kitchen-scheduler` (consent-based cooks, non-overlapping meal slots, self-report prep safety checks and completion only from the latest safe check, no food inspection or lab test); `offgrid lightning` (owner-log observations and a 30-minute wait timer that never says all-clear without observations and always keeps `official_all_clear` false, plus consent-based shelter plans and no weather feed); `offgrid lumber-grader` (salvaged piece dimensions, defects and screening for nonstructural or workshop use only, never a grade stamp or structural approval, with stop defects for paint, rot, mold, fire or char and similar hazards); `offgrid mind-check` (private consent-based self check-ins with mood, energy, stress, sleep and immediate-danger flag, always showing 988 and 911 resources, no diagnosis or crisis-service claim, and urgent crisis steps); `offgrid coop-brain` (chicken and goat groups, health and housing checks with veterinarian stop lines, alerts, owner-entered production, archive and restore, no diagnosis or treatment); `offgrid watershed` (consent-based local site labels, owner watershed observations, simple text map order and an offline lookup guide with no GPS, coordinates, addresses, map lookup, water test or network); `offgrid sharpening` (tool and hand-sharpening session log, hand-tool coaching and stop cards for grinder and mower-blade work, with a guard, eye-protection and wheel-inspection gate before any grinder session and no powered instructions); `offgrid barter-reserve` (private consent-based reserve plan with cash coverage bands, goods and skills, refusing currency amounts, currency units, addresses, ZIP codes, coordinates and stash locations, with no financial advice, prices, accounts or payments); and `offgrid welcome-wagon` (consent-based newcomer records, planned and done visits with connected, declined or needs-follow-up outcomes, and a plain checklist with no addresses, background checks, messaging, publishing or money). Shared verified official sources add `ROUND13_SOURCES` in `offgrid/field_sources.py` from CDC, EPA, USDA FSIS, U.S. Forest Service Forest Products Laboratory, NWS, SAMHSA, 988 Suicide & Crisis Lifeline, APHIS, USGS, OSHA, Ready.gov and the FTC, with `samhsa.gov` and `988lifeline.org` added to official hosts. Tests in `tests/test_field_round13.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-three audit fixes: Apprentice Mode name withdrawal now also hides the consenting-person label and marks consent withdrawn; Class-in-a-Box packages no longer copy saved personal Learning Center profile fields (goals, project, region, emergency number, units) into shareable lessons; Certification Path status now counts only verifications for learners with active consent; doctoring now saves local revocation even when the rig is unpaired, the radio is unavailable or the outbox is full, cancels queued request, approval, summary and advice messages for a revoked request, accepts a helper revoke before approval for a broadcast request, and counts incoming requests over the cap without losing earlier accepted messages from the same receive batch. Tests in `tests/test_field_round3_community.py`.
- Round-twelve follow-up batch keeps phone, Control Center and Round 11 field work local and offline with no accounts, API keys, telemetry, cloud calls, uploads, prices, checkout, hardware control or deletions: phone Field caches the last cards and checklists for offline use, warns when the offline copy is older than 24 hours, clears it on a revoked pairing, and uses the phone server as the single source for the bumped `2026-12-31.2` asset version and `offgrid-phone-v4` cache name; Control Center click-only backup forms prevent Enter from reloading and clearing typed input, and all 35 forms are covered by a guard test; Windows permission docs and the private-state docstring now match the Windows security API code, with the unused `icacls` SDDL helper removed; road-report now uses Telepathy as the single owner of road packets, dedupe and outbox, marks a report sent only when Telepathy confirms that message id was sent, refuses at the packet and outbox caps without trimming (including mixed-kind packet lists), and turning road sharing off stops relaying peer road reports and clears queued road relay rows while other kinds keep their relay behavior; `offgrid field-alerts` gives one local read-only view of open ice-load alerts, battery-watch alerts, stale road reports and queued or failed road sends with stop lines and no state changes; `offgrid night-power history` lists up to 50 saved plan snapshots newest first, checks the current plan at the real local time or `--at`, and shows whether the latest and current plans fit and match current loads, budget and night window, with no deletion or trimming at the cap; four Round 11 safety sheets (cistern disinfection, battery fire and swelling, road and trail stop lines, night-power steps) are curated field checklists in printable field packets and the phone Field page; `checklist_plain_text` drops its unused root argument and never scans saved guides; and `laundry`, `neighbor-skills` and `heritage` export printable local text or HTML copies of active visible records only, hide revoked or withdrawn content, escape HTML and refuse to overwrite existing files. Automated tests cover the 24-hour warning and a simulated close/reopen; real iPhone and Android checks remain manual steps in `docs/PHONE_FIELD_CHECKLIST.md`. Tests in `tests/test_phone_field_followups.py`, `tests/phone_field_offline.mjs`, `tests/test_field_road_shared.py`, `tests/test_field_alerts.py`, `tests/test_field_nightpower_history.py`, `tests/test_field_print_copies.py`, `tests/test_permission_docs.py`, `tests/test_control_enter_forms.py`, `tests/test_field_mode.py`, `tests/test_control_packets.py` and `tests/control_field_commands.mjs`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Round-three community-layer field tools add ten local-first, offline community tools with no accounts, API keys, telemetry, cloud calls, uploads, publishing, prices, checkout, hardware control or deletions: `offgrid mesh-map` (consent-based neighborhood mesh map using existing Convoy Telepathy last-heard reachability, separate location opt-in, hidden-not-deleted revocation and no coverage promise); `offgrid skill-swap` (opt-in neighbor skills offered and needed, exact matches and a local swap ledger with no money and hidden revoked entries); `offgrid pack-reviews` (local Ed25519-signed 1-to-5 field-pack reviews, offline signed JSON bundles, import signature checks, identity never verified and no overwritten export files); `offgrid class-in-a-box` (builds a new offline course folder from Learning Center domains or topics with printable HTML, JSON and plain-text lessons, a SHA-256 manifest, no programs or network calls and verify that rejects extra files); `offgrid certification-path` (ordered local milestones, explicit learner consent, different local verifier with evidence and confirmation, revoking a milestone also revokes later progress, no central authority or certificate); `offgrid apprentice-mode` (consent-based guided sessions from existing field checklists with ordered steps, stop lines, stop with reason, completion only after every step and name withdrawal); `offgrid blackout-mode` (one-command low-power posture plan that keeps medical, communication and critical loads, sheds comfort and deferrable loads by priority against an owner watt budget, recommends manual dimming and actions, controls no hardware and never silences alarms); `offgrid water-budget` (tank levels, reserves, daily use, rolling-window average counting zero-use days after the first entry, days-remaining estimate and low-water warnings with no quality claims); `offgrid doctoring` (consent-based OffGrid hub help over the existing convoy radio with a separate doctoring envelope protocol, per-request helper approval, requester-run built-in read-only summary checks shared only after approval, helper plain advice, no remote access, commands or auto-fix, hidden-not-deleted revoked summaries and advice and no medical advice); and `offgrid emergency-card` (household info, consented contacts and local text or script-free HTML export that reuses the existing `field_mode` emergency cards without duplicating them). Shared verified sources and the existing safety blocks are reused with no new source claims. Tests in `tests/test_field_round3_community.py`. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).
- Local panic button system (`offgrid/panic.py`, `offgrid panic`, Studio Home **Panic button**, Command Center Hub **Panic button**, phone companion **Panic button** card) adds two trigger families. **Spoken phrases** (panic phrase and quiet duress phrase) are matched only from a local transcript on the hub or phone tier; the module imports no network library, records no audio and never sends audio anywhere. **Physical paths** are the hub UI button, the phone companion widget (tap or long press) and Zigbee/BLE button pairing through the guided setup wizard (press, long press only, or both), with a long-press option that overrides the cooldown. **Response profiles** are built from safe actions only: silent alert to trusted contacts/companion/mesh, loud alarm and lights, camera record with local evidence metadata, lock/unlock and valve/power through the existing device manager policy, rover/drone go-look simulation only with existing FAA and human-confirmation gates unchanged, and call/text prompt via the paired companion when a connection exists. Weaponized actions, names and notes are refused. **Cancel** needs the owner cancel passphrase; saying "I'm OK" never cancels and is refused and logged. A **duress cancel** passphrase returns the normal canceled answer and the shared hub/phone screens look canceled, while the alert stays active, increments escalation and quietly re-alerts trusted contacts; only the owner passphrase fully cancels. The module adds false-alarm logging, dry-run test mode (no alerts, device switches, evidence or calls), anti-spam cooldown (default 30 seconds, long press bypasses), plain-language setup wizard, exact `who_alerted` channel readiness with `automatic_911: false` and a plain no-automatic-911 note, and an append-only full audit log at `.offgrid/panic/audit.jsonl` mirrored to the field action log with hidden duress entries masked on shared screens. State is stored privately at `.offgrid/panic/state.json` with PBKDF2-HMAC-SHA256 salted hashes for all phrases and passphrases. The mesh alert relay surfaces opt-in volunteers from the local Neighbor Skill Map in `who_alerted` and on Studio Home, Command Center Hub and the phone companion without alerting them automatically; revoked or unconsented neighbors never appear and the mesh alert text does not broadcast their details. Phone companion snapshot adds a `panic` block, phone actions use the `panic_` prefix, Command Center adds `GET/POST /api/panic`, Studio adds `GET/POST /v1/offgrid/panic`, and the phone assets version is `2026-12-31.2`. Tests are in `tests/test_panic.py`. See [docs/PANIC.md](docs/PANIC.md).
- Tier 3 item 12 software slice (`offgrid/appliance.py`, `offgrid appliance [setup|first-boot|check] [--strict] [--json]`) adds a software-only first-boot checklist and health check for a dedicated OffGrid computer. The check reads local software state only: Python version, workspace folder, valid workspace config, install-manifest integrity when one is present, local model file, free disk space and optional Home Assistant devices. It makes no network request, writes no file and does not change Home Assistant. It does not test or claim power, batteries, relays, sensors, radios, cooling or other hardware, and it does not claim a computer is a finished appliance. `setup` and `first-boot` print the read-only checklist and point to the existing setup, Studio Home and phone companion commands without running them or saving state; `check` exits 1 on failed checks and, with `--strict`, on warnings too. It validates a Home Assistant device registry when one is present and fails on a corrupt one. Tests are in `tests/test_appliance.py`. See [docs/APPLIANCE.md](docs/APPLIANCE.md).
- Tier 3 curated off-grid recipe packs (`offgrid/recipe_packs.py`, `offgrid recipe-pack list|show|rehearse`) add seven fixed offline packs for cabins, solar, wells, freezers, generators, leak detection and away mode. Each pack carries prerequisites, safe defaults with reasons, plain-language explanations and a rehearsal that evaluates fixed rules against typed values without contacting Home Assistant, devices or the network and without saving or enabling anything. The Studio Home panel adds **Off-grid recipe packs** with **Open pack** and **Run rehearsal** via `GET /v1/offgrid/home/packs` and `POST /v1/offgrid/home/packs/rehearse`. The packs never control a heater, pump, valve, lock, generator or fuel supply; the only control outcome is the Away mode sunset porch light, which still needs light control allowed and an `auto` policy. The Home tab's three fixed recipe cards remain the only automations OffGrid can write. Tests are in `tests/test_recipe_packs.py`, `tests/test_studio.py` and `tests/recipe_packs_browser.test.mjs`. See [docs/RECIPE_PACKS.md](docs/RECIPE_PACKS.md).
- Recipe packs now link only exact matching outcomes to the existing fixed Home cards: the Freezer pack recipe `freezer-too-warm` to **Freezer too warm**, and the Leak detection pack recipe `leak-sensor-wet` to **Leak sensor wet**. The pack detail shows **Show fixed Home card**, which scrolls to and highlights that card and moves focus to its existing Enable or Remove button when enabled (otherwise it focuses the card with the reason and reloads Home data once if the card has not loaded yet). The pack never enables, removes or writes anything; there is no new API or write path, and the fixed card keeps its home, entity, policy and ownership checks. Other pack recipes, including the Away-gated outcomes and sunset light, have no fixed-card link. The catalog exposes `fixed_recipe` on the two mapped recipe entries, and `offgrid recipe-pack show` prints the fixed card line. Tests are updated in `tests/test_recipe_packs.py` and `tests/recipe_packs_browser.test.mjs`.
- Companion app priority round adds a WireGuard-class encrypted phone link and sealed alert relay (`offgrid/companion_link.py`, `offgrid/companion_relay.py`, Command Center `GET/POST /api/companion/link`). **Tunnel**: three WireGuard configs (hub with no `ListenPort` and `PersistentKeepalive = 25`, split-tunnel phone with `AllowedIPs = 10.77.0.0/24` plus private home LAN only and never `0.0.0.0/0`, and relay) are written under `.offgrid/companion-link/`; the hub dials out so it is Starlink CGNAT safe, outbound only and needs no port forwarding. **Pairing**: single-use `offgrid-link:` QR code with X25519 key agreement, HKDF-SHA256, ChaCha20 and HMAC-SHA256 sealed packets; the self-hostable HTTPS relay stores ciphertext only with push/pull key separation and caps. **Path policy**: home Wi-Fi wins and local traffic never leaves the LAN, a WAN drop keeps the companion local, away use goes through the relay, and reconnect backs off 1 to 60 seconds. **WAN policy**: Starlink Residential unlimited now or Starlink Mini metered later, alerts are tiny sealed packets (alert 768, message 512, report summary 768, ack 192 bytes), video stays on demand and is never relayed, and a packet-size audit reports worst-case sizes. **Personal phone**: never kiosk-locked or taken over; wall/lock actions are refused with HTTP 403. The companion page adds an **Encrypted phone link** card, and Command Center adds a **Secure remote link** panel. The phone side can pair the link from the QR or a pasted `offgrid-link:` code (`link_pair`, X25519 key pair kept on the phone in `companion-link.js`) and **Check relay inbox** pulls sealed envelopes over HTTPS, checks HMAC-SHA256, decrypts and acknowledges them. Leaving-mode sealed queueing uses a durable per-alert sent marker so old alerts queue once even without Meshtastic and pushed alerts are not sent twice, tampered tunnel state with unsafe routes is dropped on load, and the relay adds CORS preflight support for the phone fetch. A real-browser companion check (`scripts/companion_browser_check.mjs` with `scripts/companion_browser_fixture.py`) runs the phone page at 390 px width with an Android user agent, pairs the link by URL code and by pasted code, pushes an alert through Leaving mode and opens and acknowledges it in the relay inbox; it found and fixed the relay base URL using `parsed.host` instead of `parsed.netloc`. The phone assets version is `2026-12-30.4` with the same `offgrid-phone-v2` cache. Tests in `tests/test_companion_link.py` and `tests/companion_link_crypto.mjs` cover RFC X25519 and ChaCha20 vectors (Python and phone JS), tunnel configs, pairing, encrypted relay round trip, reconnect, WAN-drop local fallback, packet-size audit and the personal-phone guard, with route, UI and browser-check checks in `tests/test_companion_integration.py`, `tests/test_phone_companion.py` and `tests/test_companion_browser_check.py`. OffGrid prepares configs and tracks reported paths; it does not run WireGuard, host a relay, or prove carrier, tunnel or radio behavior, and delivery is not confirmed. See [docs/PHONE_COMPANION.md](docs/PHONE_COMPANION.md).
- Guided setup, phone companion and auto-install checklist round adds three local pieces with no account or cloud. **Guided first-run setup** (`offgrid/guided_setup.py`, Command Center `GET/POST /api/guided-setup`) pairs one sensor in plain words with **Show me more**, **I've got this** and **Skip ahead** controls, a no-internet sample sensor and a local Home Assistant path; the token stays in memory and failed readings stay on the verify step. **Phone companion** (`offgrid/phone_companion.py`, `/phone/companion/`, `POST /api/companion/pair`) opens on the main phone by local-Wi-Fi QR pairing with a one-time code, is an installable PWA with a saved offline copy on the LAN, and adds Home/Leaving mode, alerts with acknowledge, a local nightly report (default 21:00), house readings, local talk-to-house text intents for safe auto-policy controls, and an opt-in Meshtastic fallback that queues unacknowledged warning and critical alerts through the paired Convoy radio bridge (automatically after a delay while Leaving mode is active, or on request) without claiming delivery or real radio hardware. **Auto-install checklist** (`offgrid/companion_apps.py`) appears in both the companion and the Android phone-hub setup page (`/api/apps`): Meshtastic, MeshCore and ATAK with official store links only, no silent installs, open verification that needs both an observed page leave and user confirmation, first-open steps (Meshtastic US region and LongFast; MeshCore preset; ATAK home-area offline tiles and Meshtastic plugin), skips, and honest offline deferral with an explicit queue button and a resume step that clears the queue without claiming the store opened. Companion refresh also turns failed device readings into unread warning alerts, a Home Assistant name collision no longer blocks guided pairing, and on Android the phone-hub setup page stays open when ready so the checklist is reachable. The phone assets version is `2026-12-30.1` with the same `offgrid-phone-v2` cache. Tests in `tests/test_guided_setup.py`, `tests/test_companion_apps.py`, `tests/test_phone_companion.py` and `tests/test_companion_integration.py`. See [docs/PHONE_COMPANION.md](docs/PHONE_COMPANION.md).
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

- Language lab fixes from the real-phone check: the panel now loads right after first-run setup, the shared Learn XP, level and streak header refreshes from each drill answer and on lesson completion, and accent-tolerant writing feedback no longer repeats "Correct." or doubles sentence periods. Reading and writing drills were checked in Chrome on a real Android phone (DOOGEE S41 Max) against the phone-hosted Command Center, so their `verified_on_phone` flag is true; listening and speaking stay false because local speech (no voice model installed) and speech recognition could not run.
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
