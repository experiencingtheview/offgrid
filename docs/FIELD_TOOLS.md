# Field tools: update, health, digest, guardian, power, voice, convoy, parts, repair, round-five, round-seven, round-eight, round-nine, round-ten, round-eleven, round-twelve, round-three community, round-thirteen, round-eight household and drone repeater tools

The first nine tools are the round-two field set. The scavenging upgrades in
sections 8 and 9 add safety and recycling depth. Sections 10 to 19 add the ten
round-five field tools: translator, tool ledger, weather, greenhouse, medical
vault, livestock guard, seed ledger, workshop spotter, camp planner and story
keeper. Sections 20 to 29 add the ten round-seven field tools: night sky,
soil doctor, sound library, emergency water, survival coach, market day,
vehicle parts interchange, quiet hours, first aid voice coach and sleep
journal. Sections 30 to 34 add the five round-eight phone-hub tools:
Guardian Angel, Time Machine for Your Land, Convoy Telepathy, Blackout Town
Square and House That Heals Itself. Sections 45 to 49 add the five round-ten
Tier 2 phone-hub tools, and the round-eleven and round-twelve sections add
local follow-ups for those five tools. The round-three community-layer section
adds ten local-first community tools, and the round-thirteen section adds ten
more local-first tools for wells, community meals, lightning, salvaged lumber,
mental health check-ins, small livestock, watershed notes, sharpening, barter
reserves and newcomer welcome visits. The round-eight household and community
field tools section at the end adds ten more local-first tools for compost,
rain barrels, fence lines, herb gardens, load securing, community bulletins,
shared tool batteries, wildfire smoke plans, skill trees and pen pal letters;
the earlier round-eight label above refers only to the five phone-hub tools.
The drone repeater deployment simulation section adds one local, simulation-only
tool for planning and testing a drone drop of a Meshtastic or MeshCore
repeater node; it owns, flies and controls no drone.

These tools help a person run an off-grid rig without a cloud account.
Everything stays on this machine. There is no sign-in, no API key, no telemetry,
no price and no checkout. Each tool keeps its state under `.offgrid/field/` in
the workspace (except the update tool, which uses the field pack's own
folder), and each tool writes its automatic actions, alerts and decisions to
`.offgrid/field/actions.json` so the digest can show them. The round-five
safety claims use the verified official sources in `offgrid/field_sources.py`.

Plain words used below:

- **Automatic action**: something OffGrid did without being asked at that
  moment. Every one is logged and can be reviewed in the digest.
- **Interlock**: a safety check that must pass before an automatic action is
  allowed.
- **Manual override**: a switch a person can use to pause automatic action.
- **Field pack**: an offline update bundle made with `offgrid field-pack`.
- **Simulator**: the built-in fake device in `.offgrid/devices.json`. It lets
  you try a flow safely before touching real hardware.

## 1. Update with rollback: `offgrid update`

One flow checks a field pack update, verifies its signature, applies it, and
puts the old version back if anything fails.

```console
offgrid update check updates/field-pack.zip
offgrid update apply updates/field-pack.zip --source /media/USB/offgrid-next --yes
offgrid update rollback updates/field-pack.zip
```

- `check` verifies every file and the signature without changing anything. A
  signature is required by default. `--allow-unsigned` accepts an unsigned pack
  only when you trust where it came from.
- `apply` needs `--yes` unless you use `--dry-run`. It first verifies the pack,
  then uses the existing verified field pack update engine, which keeps the
  previous version. If the update or a health check fails, OffGrid
  automatically rolls back and prints:
  **"The update did not work. You are back on the working version."**
  If even the rollback fails, it says so plainly and gives the manual
  `offgrid update rollback` command.
- `rollback` puts the retained previous version back.
- `--key KEYID=HEX` adds a trusted signing key.
- `--json` prints machine-readable output.

The update never touches models, `config.json` or `.offgrid/` state. This is
the same engine as `offgrid field-pack update` and `offgrid runtime`; read
[docs/FIELD_PACK.md](FIELD_PACK.md) and [docs/RUNTIME_UPDATE.md](RUNTIME_UPDATE.md)
for the lower-level tools.

## 2. Health check score: `offgrid health`

One score from 0 to 100 with the top three fixes in plain words.

```console
offgrid health
offgrid health record-tests --passed 624 --failed 0
offgrid health --json
```

Five inputs, with fixed weights: backups fresh (20), sensors alive (25),
battery trend (20), disk space (15), tests and system status (20).

- Each input is measured, or shown as **unknown**. Unknown earns zero points
  and the score is marked **provisional**. Unknown is never shown as green.
- **Backups fresh**: reads the Command Center backup schedule and the newest
  backup. No backup record means unknown. Overdue backup is a warning; twice
  the interval is a failure. An unchecked newest backup is a warning.
- **Sensors alive**: reads every point in `.offgrid/devices.json`. Every
  sensor must answer. No sensors set up means unknown.
- **Battery trend**: uses a battery point named `battery` (or a point with
  `battery` in its name) and saves one sample per check in
  `.offgrid/field/battery-history.json`. Fewer than two samples means unknown.
  The default thresholds (warn at 20% or a 15 point drop per day; fail at 10%
  or a 30 point drop per day) are OffGrid defaults, not a battery maker's
  limits.
- **Disk space**: stays OK at 5 GB or more free, warns below that, and fails
  under 1 GB free or at 98% used.
- **Tests and system status**: checks that OffGrid's files load and no runtime
  update is stuck. Tests are only reported from a saved result. OffGrid does
  not claim tests passed unless you save the result with
  `offgrid health record-tests`.

The score exits 1 when any input fails. Unknown inputs do not fail the command;
they lower the score and stay visible.

## 3. "What did you do while I was gone?" digest: `offgrid digest`

A daily summary of automatic actions, alerts and decisions, with a reviewable
record.

```console
offgrid digest
offgrid digest --day 2026-12-21 --offset-minutes -300
offgrid digest review ab12cd34ef56 --status accepted --note "Called the neighbor"
offgrid digest record --title "I turned off the pump" --category action
```

The digest reads `.offgrid/field/actions.json` and groups one local calendar
day into actions, alerts and decisions. Each line has a time, who acted, what
happened, a detail and an id. Mark an entry **reviewed**, **accepted** or
**dismissed** with an optional note. The digest only shows entries that were
actually recorded; an empty day says so. Secrets in titles and details are
redacted before saving. Nothing here sends data anywhere.

## 4. Freeze and leak guardian: `offgrid guardian`

Watches a temperature sensor and a water leak sensor, raises alerts in plain
words, and can close a water valve after a leak is confirmed.

```console
offgrid guardian setup --device cabin --temperature-point temp \
  --leak-point leak --valve-point valve
offgrid guardian run
offgrid guardian override on --minutes 60 --note "checking the valve"
offgrid guardian override off
offgrid guardian status
offgrid guardian thresholds
offgrid guardian off
```

- **Thresholds** (conservative defaults, earlier than freezing on purpose):
  frost warning at 5 C (41 F), freeze danger at 2 C (36 F). Water freezes at
  0 C (32 F). Sources: FEMA, *Preventing and Thawing Frozen Pipes*; FEMA and
  American Red Cross cold-weather pipe guidance; FEMA and American Red Cross
  water damage guidance. These are OffGrid defaults, not a manufacturer limit.
- **Escalation**: notice, warning, critical. A frost warning goes to freeze
  danger when it gets colder. Any active leak reading is critical. A sensor
  that does not answer raises a warning and says the reading is unknown.
- **Valve shutoff**: after the leak reading stays active for 2 checks in a row
  (change with `--confirm-readings N`), the guardian asks the device registry to
  close the water valve. It respects the registry's write policy. If the valve
  is read-only, missing or does not confirm it closed, the guardian says so and
  tells you to close the main water valve by hand. The valve only closes when
  `auto_shutoff` is on; turn it off with `--no-auto-shutoff` at setup.
- **Manual override** always wins: alerts still show, but the valve is not
  moved. A timed override ends by itself.
- **Every action is logged**: alerts on escalation, valve moves, refusals,
  override changes and recovery.
- **Hardware status**: tested against the built-in sensor simulator only. No
  real sensor or valve hardware has been tested or is claimed. This is an
  operator helper, not a safety-rated controller.

## 5. Generator and fuel tracker: `offgrid power`

Tracks runtime hours, fuel trend and maintenance reminders, and checks safe
autostart. Autostart is off by default.

```console
offgrid power add "Garage generator" --make Generac --model GP6500
offgrid power log garage-generator --run-hours 2.5 --fuel-percent 70
offgrid power status garage-generator
offgrid power service garage-generator
offgrid power config garage-generator --co-location outdoors --distance-ft 25
offgrid power config garage-generator --autostart on
offgrid power autostart garage-generator --reason "battery low" --fuel-percent 70
offgrid power manual-stop garage-generator --reason "oil change needed"
offgrid power clear-override garage-generator
```

- **Runtime hours** add up from your log entries. **Fuel trend** compares fuel
  readings against runtime hours and says how many points per hour it is using.
  It says there is not enough data until two readings at different runtime
  hours exist.
- **Maintenance reminder** is due soon at 90% of the service interval and
  overdue at 100%. The default 100-hour interval is a placeholder: use the
  number in your generator's manual.
- **Autostart interlocks**: autostart must be turned on, no manual stop is set,
  no fault is recorded, the generator location is `outdoors`, it is at least
  20 ft (6 m) from doors, windows and vents (CDC and CPSC generator guidance),
  fuel is known and at least 25%, and maintenance is not overdue. Any unknown,
  indoor, garage or enclosed value blocks the start. OffGrid never auto-starts
  where a carbon-monoxide risk is possible.
- **Why it started or stopped** is always logged, along with every blocked
  decision. `manual-stop` always works and blocks autostart until you clear it.
- OffGrid does not start or stop real hardware by itself. The autostart command
  records the decision and reports whether a start would be allowed.

## 6. Offline voice control: `offgrid voice`

Local wake word and local speech only. Five core commands. Off by default.

```console
offgrid voice enable
offgrid voice listen
offgrid voice command "hey offgrid status"
offgrid voice say "The valve is closed"
offgrid voice disable
```

- **Opt-in**: everything except `status`, `enable` and `disable` refuses to
  work until you run `offgrid voice enable`.
- **Local only**: speech input uses the existing local recorder and local
  speech-to-text on this machine (built-in system recognizer, local Whisper or
  whisper.cpp). Speech output uses a local voice already installed. There is
  no cloud voice and no audio leaves the machine.
- **Wake word**: the default is `hey offgrid`. A command must contain the wake
  word before it runs.
- **Visible listening indicator**: while listening, the command shows
  `[listening]`; the status shows whether it is listening. It is never shown
  when the microphone is off.
- **The five commands**:
  - **status** — a short plain health summary.
  - **lights** / **lights on** / **lights off** — check or switch configured
    lights, respecting the device registry policy.
  - **water** / **water off** — report water status, or close the configured
    water valve. It never opens water by voice.
  - **alert me** — records an alert in the digest.
  - **quiet** — stops speaking until you say `voice on` or `stop quiet`.

## 7. Convoy mode: `offgrid convoy`

Two or more rigs share alerts and location over Meshtastic after explicit
pairing and consent. Nothing is shared by default.

```console
offgrid convoy create "Trail run" --member "Rig A"
offgrid convoy invite
offgrid convoy join ogc1... --consent --name "Rig B"
offgrid convoy share alerts on
offgrid convoy share location on
offgrid convoy share-location 38.123 -110.456
offgrid convoy send "Stopped for a flat tire"
offgrid convoy inbox
offgrid convoy revoke alerts
offgrid convoy revoke member MEMBER_ID
offgrid convoy revoke all
offgrid convoy leave --yes
```

- **Explicit pairing**: an invite code carries the private channel key. Share
  it only with trusted people. Joining needs `--consent`; without it, nothing
  happens.
- **Nothing shared by default**: a new convoy and a joined rig both have alert
  sharing and location sharing off. Turn each on with `share`.
- **Everything revocable**: `revoke alerts`, `revoke location`, `revoke all`,
  `revoke member ID` (removes the member and rotates the channel key, so
  everyone must be re-invited) and `leave` (wipes local convoy state and key).
- **Private channel and key**: messages are authenticated with the channel
  key. The key is never written to the digest or shown in status.
- **Coverage**: `Coverage depends on radios in range. OffGrid does not promise
  coverage from other people's nodes.` OffGrid cannot make other people's
  Meshtastic nodes forward your messages.
- **Radio link**: the tool has a small transport interface. A loopback file
  transport is included for two-rig tests. A real Meshtastic bridge plugs into
  the same interface. The envelope encryption is a stdlib-only authenticated
  layer for the simulation and is not independently audited; a real radio link
  uses the Meshtastic channel key.

## 8. Scavenger's parts library: `offgrid parts`

Catalogs salvaged parts with photos, specs, possible uses and safety flags.
Local-first. Entries leave the machine only when you export them.

```console
offgrid parts add "Old microwave capacitor" --category electronics \
  --spec capacitance=1uF --use "spare part" --photo photos/cap.jpg
offgrid parts list --hazardous
offgrid parts search "spare part"
offgrid parts show 1a2b3c4d
offgrid parts export 1a2b3c4d --out share/cap.json
offgrid parts export-all --out share/parts.json
offgrid parts import share/cap.json
offgrid parts remove 1a2b3c4d --yes
offgrid parts recycling 1a2b3c4d
offgrid parts recycling
```

- **Hazardous salvage is flagged first** in plain words. Every flag carries
  the same complete safe path (schema v2): what the hazard is, how to spot it,
  protective equipment, what to do, cleaning, testing, storage, a do-not-use
  line, proper disposal, recycling sorting and the official sources. Built-in
  rules cover lithium batteries, capacitors and mains appliances, refrigerant
  systems, CRT screens, e-waste, fuel and gas containers, compressed gas,
  asbestos, lead paint, mercury, smoke detectors, sharps, mold or
  contamination, mains voltage and unknown liquids or chemicals. You can add
  your own flag with `--hazard`; it gets the same full safe path.
- An item that matches no rule is not silently green: it shows a full
  "Not assessed. Check it over before you trust it." caution with recognize,
  gear, cleaning, testing, storage, do-not-use and disposal lines.
- **Sources and provenance**: hazard claims name an official publisher (EPA,
  OSHA, CDC/NIOSH, NRC, CPSC) with title and URL. Entries store
  `hazard_schema`, `ruleset`, `hazard_sources` and `recycling` guidance;
  exports carry the same provenance and imports check hazards again locally.
  No numeric thresholds or local rules are invented.
- **Recycling guidance** (`offgrid parts recycling [ID]`): sorting, safe
  decontamination, when disposal is the correct answer, and questions to ask
  your local solid waste agency or household hazardous waste site. OffGrid
  does not know your local rules and says so.
- **Photos** are copied into `.offgrid/field/parts/photos/`. They are never
  uploaded. Export puts metadata into the exact `--out` file you name; add
  `--with-photos` to include photo data.
- There are no prices, no checkout and no publishing. Remove only removes the
  catalog entry, not your photo files.

## 9. Repair companion: `offgrid repair`

A description or photo of a broken item becomes a guided diagnosis tree, a
tools and parts list, and step-by-step repairs with safety stops. It works
offline and cites your saved manuals by title, page or line.

```console
offgrid repair start --item "bicycle" --symptom "tire is flat" --photo photos/wheel.jpg
offgrid repair answer SESSION_ID 1
offgrid repair show SESSION_ID
offgrid repair list
offgrid repair close SESSION_ID
```

- **Photo**: saved as a reference only. OffGrid does not analyze the image; the
  diagnosis uses your description, and the plan says so.
- **Conservative scope**: only low-risk repairs have trees: bicycle, wooden
  furniture, clothing and zippers, portable lamps (unplug first; damaged cords
  stop), and a dripping tap or sink drain (hand-tighten only).
- **Stop and get help**: gas or carbon-monoxide smell, mains electricity or a
  sparking panel, a swollen lithium battery, fuel systems, vehicle brakes or
  airbags, sealed refrigerant, structural or height work, medical devices,
  mold, asbestos or lead, water near electrical parts, and compressed gas
  return a STOP card with no steps, tools or parts.
- **Scavenging and recycling options**: every plan, stop card and
  outside-scope card lists four branches: reuse the repaired item, salvage
  usable parts, recycle or dispose properly, and buy a replacement. Each
  branch has a safety line, safe procedure, get-help lines and sources.
  On a stop card the reuse and salvage branches say not to reuse or salvage.
  The recycle branch carries sorting, decontamination, local-rule questions
  and the disposal-is-correct guidance. Results record provenance: the
  ruleset, detected hazard topics and official source URLs.
- **Manual citations**: the plan searches your imported Library manuals and
  shows the real manual title with page or line and a short quote. If no saved
  manual matches, it says so and tells you to follow your product manual.
  OffGrid never makes up a citation or a safety-critical procedure.

## 10. Offline translator and phrasebook: `offgrid translator`

Local Spanish and English phrase cards for emergencies, medical needs and
mechanical trouble, with local speech only.

```console
offgrid translator list --category emergency --lang es
offgrid translator search "ambulance"
offgrid translator translate "Where does it hurt?"
offgrid translator say em-ambulance --lang es
offgrid translator listen --lang es
```

- **Cards**: 24 curated cards (8 emergency, 8 medical, 8 mechanical). Every
  card has English, Spanish and a plain usage note. A disclaimer says these
  are general phrases, not medical or legal advice, and to call local
  emergency services and follow dispatcher instructions.
- **Speech out**: uses the local voice engine already installed on this
  machine. It never falls back to a cloud voice and says plainly when no local
  engine is available.
- **Speech in**: uses an injected local recognizer when one is set up. Without
  one it says local speech input is not set up and that no audio left the
  machine.
- **No state**: there is no account, key, price or network call.

## 11. Tool library ledger: `offgrid tools`

Tracks tools lent to neighbors, with due dates, condition photos and optional
mesh sharing.

```console
offgrid tools add "Torque wrench" --category hand-tool
offgrid tools lend TOOL_ID --to "Ana" --due 2027-01-15
offgrid tools return TOOL_ID --note "clean" --photo photos/wrench.jpg
offgrid tools condition TOOL_ID --note "rust on jaw" --photo photos/jaw.jpg
offgrid tools overdue
offgrid tools mesh --direction send --file .offgrid/field/tool-radio.jsonl --consent
offgrid tools mesh --direction receive --file .offgrid/field/tool-radio.jsonl
```

- **Due dates**: ISO `YYYY-MM-DD`. A tool due today is not overdue. Lending an
already-lent tool is refused.
- **Condition photos** are copied into `.offgrid/field/tools/photos/` with a
  SHA-256 record. The original file is never changed or deleted. OffGrid does
  not analyze the photo.
- **Mesh** uses the existing file-backed radio transport from `field_convoy`.
  Sending requires `--consent`; without it nothing is written. Receiving adds
  tools with new ids only and never overwrites local entries. A real
  Meshtastic bridge can implement the same transport later. No real radio
  hardware has been tested.
- **No deletion**: returning a tool keeps its history events.

## 12. Weather station brain: `offgrid weather`

Reads local sensors or manual readings, keeps a bounded history, and gives a
local trend estimate with frost, wind and arroyo cues.

```console
offgrid weather setup --device cabin --temperature-point temp --rain-point rain \
  --wind-point wind --note "dry arroyo behind camp" --wind-warn-mph 25
offgrid weather record --temp-c 4 --rain-mm 3 --wind-mph 12
offgrid weather run
offgrid weather forecast
offgrid weather alerts
offgrid weather history --limit 20
offgrid weather sources
```

- **Local trend only**: `forecast` compares your own readings and says plainly
  that it is a local trend from your own readings, not an official forecast.
  It does not claim a weather model.
- **Frost cues**: OffGrid conservative defaults warn at 5 C (41 F) and call
  freeze danger at 2 C (36 F), earlier than freezing on purpose. These are
  OffGrid defaults, not a manufacturer limit. Sources: NWS cold weather and
  frostbite guidance.
- **Wind**: no default danger line is invented. A wind cue appears only after
  you set `--wind-warn-mph`. Source: NWS wind safety.
- **Arroyo or wash**: when your site notes mention an arroyo, wash or dry creek
  and rain is recorded or the local trend shows rain, a critical watch says
  arroyos can fill with fast-moving water in seconds and never to walk or drive
  through it. Sources: NWS arroyo and flood guidance.
- **Unknown stays unknown**: a sensor that does not answer is shown as unknown,
  not clear.
- **Every cue** carries why, recognize, safe procedure, stop-and-get-help and
  official source records. Sensor checks use the built-in simulator only.

## 13. Greenhouse Autopilot Lite: `offgrid greenhouse`

Local vent, fan and water decisions by temperature and soil moisture, a frost
alarm and a crop calendar.

```console
offgrid greenhouse setup --zone north --vent-open-c 28 --fan-on-c 30 --water-below-pct 25
offgrid greenhouse reading --zone north --temp-c 31 --moisture-pct 20
offgrid greenhouse evaluate --zone north
offgrid greenhouse autopilot on
offgrid greenhouse override on
offgrid greenhouse crop-add "Tomato" --sow-date 2027-03-15 --days-to-harvest 75
```

- **No invented thresholds**: OffGrid ships no automatic vent, fan or water
  setpoints. Leave one unset and that action is blocked with a plain reason;
  set it from your crop guide or equipment manual.
- **Off by default**: autopilot starts off, respects a manual override, and
  only calls an optional local actuator callback when autopilot is on,
  override is off and the action is allowed. OffGrid never controls mains
  electricity itself.
- **Frost alarm**: 5 C warning and 2 C danger are OffGrid defaults earlier than
  freezing (NWS cold guidance). During a frost warning or danger, automatic
  watering and venting are blocked with a reason.
- **Heater CO safety**: never use an unvented fuel heater in a greenhouse. CO
  is invisible and odorless; vent exhaust outside and provide combustion air
  (CDC, CPSC, University of Florida IFAS Extension). Pesticide guidance follows
  EPA label and ventilation advice.
- **Crop calendar**: days to harvest are only the number you enter from your
  seed packet. OffGrid does not invent days. Harvest estimates appear only when
  you gave a number.
- **Readings**: manual entries or the built-in device simulator only. No real
  greenhouse hardware was tested.

## 14. Medical vault: `offgrid medical`

An encrypted on-device vault for medications, allergies, conditions, emergency
contacts and a directive, with a QR summary that leaves the vault only on the
owner's explicit action.

```console
set OFFGRID_MEDICAL_PASSPHRASE in your environment or use --passphrase-file
offgrid medical init --consent --passphrase-env OFFGRID_MEDICAL_PASSPHRASE
offgrid medical add --section medications --name "Aspirin" --dose "81 mg" --passphrase-env OFFGRID_MEDICAL_PASSPHRASE
offgrid medical show --passphrase-env OFFGRID_MEDICAL_PASSPHRASE
offgrid medical share --sections medications,allergies --owner-name "Sam" --confirm --passphrase-env OFFGRID_MEDICAL_PASSPHRASE
```

- **Consent first**: `init` needs `--consent` and refuses to overwrite an
  existing vault. Nothing is stored before that.
- **Encrypted**: all medical content sits inside one authenticated encrypted
  blob made with the existing Command Center backup encryption (PBKDF2,
  ChaCha20, HMAC-SHA256). The passphrase is never a normal argument; use
  `--passphrase-env NAME`, `--passphrase-file PATH`, or a hidden prompt. The
  passphrase cannot be recovered.
- **Owner-only QR share**: `share` refuses without `--confirm`. It includes
  only the sections you select, adds the owner name, a timestamp and a plain
  disclaimer that this is self-reported information, not a medical record.
  It does not write a plaintext file unless you name `--svg-out`.
- **Limits**: self-reported information, not a medical record. Encryption
  protects the file at rest only and cannot protect a compromised device or an
  unlocked screen. The code has not had an independent security audit. Call
  local emergency services for an emergency. Source: Ready.gov family
  emergency planning.
- **No plaintext logs**: the action log gets a generic event only, never
  medication names, conditions or contacts.

## 15. Livestock and pet guardian: `offgrid livestock`

Local checks for fence breach, low trough, movement change, coyote sighting
patterns and heat stress.

```console
offgrid livestock setup north --trough-low-pct 20 --heat-watch-c 30
offgrid livestock fence north --status breach --note "gate open to road"
offgrid livestock trough north --level-pct 15
offgrid livestock movement north --movement low
offgrid livestock coyote north --time 02:30 --note "heard near east fence"
offgrid livestock heat north --animal "goats" --temp-c 33 --panting
offgrid livestock check
offgrid livestock patterns
```

- **Fence breach** is an immediate critical alert. Check the details and act
  safely; do not chase an animal onto a road.
- **Trough low** has no default percentage. Set `--trough-low-pct` from your
  own plan; without it, a reading is recorded with a notice that no low level
  is set.
- **Heat stress**: observed signs (panting, drooling, weakness, collapse) raise
  a warning or critical alert with a call-a-veterinarian stop line. A hot
  weather watch only uses a temperature you set from your vet or extension
  guide. Sources: CDC heat and pets, NWS heat, Ready.gov animals.
- **Movement** is what you enter. A changed level asks you to check animals,
  fence and water; no baseline is invented.
- **Coyote patterns** summarize your own sighting notes by time band and
  pasture. This is a note summary, not a forecast or animal identification.
  Secure feed and small animals, never feed or approach wildlife, and call
  local animal control or a wildlife agency for a sick or aggressive animal.
- **Every alert** has why, recognize, safe procedure, stop-and-get-help and
  official sources. This is not veterinary advice.

## 16. Seed and harvest ledger: `offgrid seeds`

Plantings, germination tests, yields, saved seed viability and swaps.

```console
offgrid seeds planting-add "Tomato" --variety Roma --sow-date 2027-04-01
offgrid seeds germination PLANTING_ID --tested 20 --germinated 17
offgrid seeds yield-add PLANTING_ID --amount 12 --unit kg --date 2027-08-01
offgrid seeds lot-add "Tomato" --variety Roma --source saved
offgrid seeds viability LOT_ID --tested 10 --germinated 8
offgrid seeds swap-add LOT_ID --with "Ana" --offered "Tomato seed" --wanted "Basil seed"
offgrid seeds summary
```

- **Germination math**: percent is germinated divided by tested, rounded to one
  decimal. Percentages are simple math on your counts.
- **Interpretation**: bands follow University of Illinois Extension and USDA
  seed testing guidance: 70 to 90 percent can still be used but sow a little
  heavier; fewer than 50 to 60 percent: probably best to buy new seeds. The
  60 to 69 percent gap is labeled borderline because the source gives no firm
  rule there. This is guidance, not a guarantee.
- **Yields** sum by unit. **Saved seed lots** store viability tests separately
  from plantings.
- **Swaps** are a local ledger of offers, wants and status. No prices, no
  checkout and no publishing; no contact details beyond a name.

## 17. Workshop safety spotter: `offgrid workshop`

Warns before injury when a rotating tool is used without eye protection, with
loose clothing or jewelry, without a guard, or when solvents are near heat.

```console
offgrid workshop setup
offgrid workshop check --tool "Table saw" --rotating-tool on --eye-protection no \
  --guard fitted --solvent none
offgrid workshop check --tool "Grinder" --rotating-tool on --eye-protection yes \
  --guard fitted --loose-clothing on --solvent none
offgrid workshop check --solvent near-heat --ventilation no
offgrid workshop camera --frame photo.jpg
offgrid workshop sources
```

- **Warns before injury**: each warning names the hazard (`why`), how to spot
  it (`recognize`), a safe setup, a safe procedure and a stop-and-get-help
  line, with official OSHA, CDC and CPSC sources.
- **Required checks**: missing or unknown eye protection with a rotating tool
  is critical; loose clothing, hair, jewelry or gloves near rotating parts is
  critical entanglement risk; missing guard is critical; solvent near heat or
  ignition is critical fire risk; powered tool with a hazard asks you to stop
  and lock out first.
- **Camera limits**: OffGrid has no built-in vision model and does not analyze
  camera images by itself. `camera` with no local detector says the view is
  unknown and never gives an all-clear. A local detector can be injected in
  Python; structured observations work without one.
- **Unknown is not clear**: unobserved eye protection or guard keeps
  `safe_to_start` false.

## 18. Convoy camp planner: `offgrid camp`

Shared water, power and fuel with spare capacity, layout checks, quiet hours
and perimeter notes.

```console
offgrid camp create "Base camp"
offgrid camp add-rig "Rig A" --water-l 80 --people 2 --days 2 --power-wh 1200 --fuel-l 30
offgrid camp set-spot "Rig A" --zone tent --outdoors yes
offgrid camp set-spot "Generator" --zone generator --outdoors yes --distance-ft 25
offgrid camp quiet --start 22:00 --end 06:00
offgrid camp perimeter-add "dry wash east" --hazard flood
offgrid camp plan
```

- **Shared resources**: totals show supply, need, spare and shortfall for water,
  power and fuel. A reserve percentage is user-set only (default 0). When you
give people and days and no water use rate, water need uses the Ready.gov
  planning estimate of one US gallon (3.785 L) per person per day. Supplies
  and use rates are your estimates.
- **Generator layout**: a generator must be marked outdoors and at least 20 ft
  from sleeping spots, per CDC and CPSC guidance. Indoor placement or under
  20 ft is critical; unknown distance warns. A generator in the quiet zone gets
  a quiet-hours notice.
- **Quiet hours**: 24-hour `HH:MM`, crossing midnight allowed; start and end
  must differ.
- **Perimeter**: flood-hazard notes warn with NWS arroyo and flood guidance;
  general notes keep a checklist. This tool does not replace official weather
  warnings or local rules.

## 19. Story keeper: `offgrid story`

Keeps oral history transcripts on this machine, searchable, with owner-made
backups.

```console
offgrid story transcribe --seconds 30
offgrid story add --title "First winter" --speaker "Grandpa" --text "We melted snow for water." --tag water
offgrid story search "snow"
offgrid story backup --out /media/USB/stories-backup.json
offgrid story verify --file /media/USB/stories-backup.json
offgrid story restore --file /media/USB/stories-backup.json
```

- **Local transcription**: uses an injected local transcriber or the existing
  local microphone speech-to-text path. With no local engine it says so plainly
  and never uploads audio. Transcripts can contain errors.
- **Search**: case-insensitive substring search over title, speaker, text and
  tags.
- **Owner backups**: `backup` writes an unencrypted JSON file to the exact path
  you name, with a SHA-256 checksum. `verify` checks it and plainly reports a
  changed file. `restore` adds stories with new ids only; it never overwrites
  local stories or deletes anything. Keep the file private.
- **Privacy**: stories are stored unencrypted in `.offgrid/field/stories.json`.
  Source audio is only referenced, never copied or deleted.

## 20. Night sky guide: `offgrid sky`

Offline stars, planets and approximate ISS passes, with Sun-viewing safety.

```console
offgrid sky setup --lat 40.0 --lon -105.0 --note "back porch"
offgrid sky stars --at 2026-12-21T03:00:00Z --min-alt 10
offgrid sky catalog --name Sirius
offgrid sky planets --at 2026-12-21T03:00:00Z
offgrid sky iss --tle local-iss.tle --hours 24
offgrid sky safety
```

- **Stars**: 40 bright stars with J2000 coordinates. Altitude and azimuth use
  a simple local sidereal calculation. Polaris altitude is close to your
  latitude in the north. This is an approximate guide, not an ephemeris.
- **Planets**: Mercury through Saturn use low-precision orbital elements and
  are labeled approximate, not for navigation.
- **ISS**: OffGrid never downloads a TLE. Without a local TLE file you
  provide, `iss` says so and invents no pass. With a local TLE it gives
  approximate passes from a simplified orbit model. Confirm with an official
  source before relying on a time.
- **Sun safety**: never look at the Sun without certified solar filters.
  Ordinary sunglasses and homemade filters are not safe. Never point
  binoculars or a telescope at the Sun without a solar filter over the front
  of the optics. Sources: NASA and NPS. Cold night note from NWS cold safety.
  Every safety block carries why, recognize, safe procedure and get-help line.

## 21. Soil doctor: `offgrid soil`

Soil test notes, a hashed photo reference and safety sheets for scavenged
amendments.

```console
offgrid soil test-add --ph 6.2 --nitrogen 12 --phosphorus 8 --potassium 30 --organic-matter 4
offgrid soil photo-add --photo photos/soil.jpg
offgrid soil interpret
offgrid soil amendments
offgrid soil amendment-check wood_ash --ph 7.2
offgrid soil amendment-check manure --for-edible yes
offgrid soil amendment-check mystery_dust
```

- **Photo**: copied and hashed as a reference. OffGrid does not analyze the
  image and says so.
- **pH**: the cited extension ideal range for most garden plants is 6.0 to
  6.5. Above that, wood ash is blocked with a reason. Below it, get a soil
  test or extension advice before adding lime or wood ash.
- **Lead**: EPA soil lead hazard values are 400 ppm in a play area and 1,200
  ppm average bare soil in the rest of the yard. A high reading raises a
  critical alert with gloves, raised beds, handwashing and lab testing steps.
  A lower reading is not an all-clear because states and lab methods differ.
- **Amendments**: guides for compost, wood ash, manure, leaves, coffee grounds
  and eggshells. Wood ash is highly alkaline: wear protective glasses, do not
  use around acid-loving plants or on high-pH soil, and test first. Manure and
  immature compost carry pathogens: gloves, discard gloves, wash hands with
  soap for at least 20 seconds. Compost avoids meat, bones, grease, dairy, pet
  waste, diseased plants, charcoal or coal ash and pressure-treated wood.
  Unknown scavenged material gets a critical do-not-use stop.
- **No rates**: OffGrid does not calculate fertilizer rates or replace a lab
  test or local extension service.

## 22. Sound library of place: `offgrid sound`

Local ambient recordings with metadata, search and consent-based microphone
use.

```console
offgrid sound enable --consent
offgrid sound record --title "Dawn birds" --place "east fence" --seconds 20 --tag morning
offgrid sound import --file recordings/creek.wav --title "Creek" --place "lower wash"
offgrid sound search creek
offgrid sound play CLIP_ID
offgrid sound disable
```

- **Consent**: microphone recording is off by default. `enable` needs
  `--consent`; `disable` revokes it at once. Saved clips stay.
- **Local only**: recording uses an injected local recorder or the local
  microphone path. With no local recorder it says so and records nothing.
  Audio is copied into `.offgrid/field/sounds/audio/` with SHA-256. Originals
  are never changed or deleted. OffGrid does not identify sounds.
- **Privacy**: get consent before recording people or private conversations.
  Notes and audio are stored unencrypted on this machine.

## 23. Emergency water finder: `offgrid water`

Offline water source notes and treatment guidance.

```console
offgrid water add-source "Roof rain" --kind rain --tested untested --note "clean tarp"
offgrid water list
offgrid water guidance
offgrid water treatment
offgrid water plan
offgrid water citations
```

- **No locator**: OffGrid has no water map or spring database and cannot find
  water for you. It organizes your notes and treatment options.
- **Treatment**: boil clear water at a rolling boil for 1 minute, or 3 minutes
  above 6,500 feet (CDC). Filter cloudy water first through clean cloth, paper
  towel or coffee filter, or let it settle. Filtering then disinfecting is the
  next best option; chemical disinfectants do not work as well as boiling for
  Cryptosporidium and Giardia and must follow the product label. OffGrid
  prints no bleach or iodine doses.
- **Limits**: boiling will not make water with harmful chemicals or
  radioactive material drinkable. A do-not-drink advisory means use
  commercially bottled water. Never walk or drive into flood water to collect
  water. Never store drinking water in containers that held toxic chemicals.
- **Warnings**: untested or unknown surface water raises a warning with why,
  recognize, safe procedure and get-help line. Sources: CDC and Ready.gov.

## 24. Heat and cold survival coach: `offgrid survival`

Sourced heat index, wind chill, frostbite and hypothermia guidance.

```console
offgrid survival heat --temp-f 96 --humidity 65
offgrid survival cold --temp-f 0 --wind-mph 15
offgrid survival assess --temp-c 41 --humidity 30
offgrid survival assess --temp-c 2 --wind-mph 20 --body-temp-c 34 --wet
offgrid survival assess --temp-c 5 --indoor-fuel-heater
offgrid survival sources
```

- **Heat index**: uses the NWS heat index formula. At 96 F and 65 percent
  humidity the heat index is about 121 F. Risk bands follow the NWS table:
  80 to 90 F fatigue possible; 90 to 105 F sunstroke, cramps or exhaustion
  possible; 105 to 130 F likely and heatstroke possible; 130 F or higher
  heatstroke highly likely. Full sun can raise the heat index by up to 15 F.
  Without humidity the coach says the heat index is unknown.
- **Wind chill**: uses the NWS wind chill formula when temperature is 50 F or
  below and wind is above 3 mph. At 0 F and 15 mph, wind chill is about
  -19 F and exposed skin can freeze in about 30 minutes. Frostbite bands:
  about 30 minutes at -15 F wind chill or lower, about 10 minutes at -35 F or
  lower, and about 5 minutes at -60 F or lower (NWS chart).
- **Hypothermia**: body temperature below 35 C (95 F) raises a critical alert:
  call emergency services, get dry, warm the body core slowly, do not rub
  limbs (NWS).
- **Carbon monoxide**: using an indoor fuel-burning heater or generator raises
  a critical CO alert. CO is invisible and odorless; never run fuel-burning
  devices indoors or in an enclosed space (CDC, CPSC).
- **Every alert** has why, recognize, safe procedure, stop-and-get-help and
  official source records. General guidance only, not medical advice.

## 25. Market day assistant: `offgrid market`

Owner-priced inventory, printable labels and local sales bookkeeping.

```console
offgrid market item-add "Tomatoes" --quantity 10 --unit lb --price 3.50 --currency USD
offgrid market item-list
offgrid market labels --out labels/sheet.txt --seller "Sam's garden"
offgrid market sale ITEM_ID --amount 2
offgrid market sales
offgrid market summary
offgrid market rules
```

- **Guardrail conflict, stated plainly**: the request asked for pricing and
  sales, while the guardrails say no prices, checkout or publishing. OffGrid
  resolves this by allowing only the price text you type for your own label
  and sales totals for your own records. There is no price database, no price
  suggestion, no price feed, no checkout, no payment processing and no
  publishing. No currency conversion.
- **Labels**: text or simple SVG. `labels --out FILE` writes only to the exact
  file you name and refuses links. Nothing is written without `--out`.
- **Sales**: a sale lowers stock; selling more than you have is refused.
  Totals use your entered amounts rounded to 2 decimal places by currency.
- **Local rules**: OffGrid does not know your market, health department or
  labeling rules. Rules differ by state, locality and market; check with your
  farmers market, local health department or agriculture office. Source: USDA
  farmers market rules (local health rules also apply).
- **No deletion**: records are kept for your own review.

## 26. Vehicle parts cross-reference: `offgrid interchange`

Local notes about salvaged parts and vehicles you recorded, with strong
safety warnings for safety-critical parts.

```console
offgrid interchange add --part "Front brake pads" --oem BP-1 --donor "2010 Civic" --fits "2010 Civic"
offgrid interchange search brake
offgrid interchange fit PART_ID --target "2010 Civic"
offgrid interchange add --part "Driver airbag module" --category airbags --donor "2012 Focus"
offgrid interchange safety PART_ID
offgrid interchange summary
```

- **No interchange database**: OffGrid has no manufacturer compatibility data
  and does not verify fitment. A match is only a record you entered, labeled
  `owner_recorded_unverified` or `owner_recorded_verified`. A target vehicle
  not in your notes is `not_recorded`; OffGrid never says it fits.
- **Safety-critical parts**: brakes, steering, suspension, airbags, seatbelts,
  fuel, wheels and tires, and structure are flagged by category or part words.
  Even a verified note asks for qualified inspection before driving.
- **Airbags and restraints**: airbags deploy once and must be replaced at an
  authorized repair center. Never buy or install counterfeit or substandard
  airbag, inflator or seatbelt pretensioner parts; ask for proof they meet OEM
  specifications. Sources: NHTSA, PHMSA, California BAR.
- **Revived salvage vehicles** need a safety systems inspection covering
  structure, brakes, steering, suspension, tires and wheels, recalls and a
  road test (California BAR). Local rules differ.
- **No prices** and no deletion of your notes.

## 27. Quiet hours enforcer: `offgrid quiet`

Holds back only OffGrid's own non-urgent notices during the hours you choose.

```console
offgrid quiet enable --consent
offgrid quiet schedule --start 22:00 --end 06:00
offgrid quiet check --level notice --title "Digest ready"
offgrid quiet check --level critical --title "CO alarm"
offgrid quiet override --on --minutes 30
offgrid quiet disable
```

- **Not a physical alarm control**: this tool only filters OffGrid notices,
  reminders and info messages. It never controls phones, radios or physical
  alarms, and it never silences smoke or carbon monoxide alarms. Never remove
  alarm batteries or disable an alarm; disabling one can be deadly. Sources:
  USFA, CPSC, CDC.
- **Critical alerts always pass**: warning, critical and emergency levels are
  never held back, even inside quiet hours.
- **Off by default**: `enable` needs `--consent`; `disable` revokes it.
  Schedules may cross midnight. A timed override allows notices until it ends.
  Held notices are logged. This is separate from camp quiet hours.

## 28. First aid voice coach: `offgrid first-aid`

Hands-free, sourced first aid steps read aloud locally, with next, previous,
repeat and stop voice commands.

```console
offgrid first-aid list
offgrid first-aid start bleeding
offgrid first-aid next
offgrid first-aid previous
offgrid first-aid repeat
offgrid first-aid listen --seconds 6
offgrid first-aid stop
offgrid first-aid sources
```

- **Call first**: every scenario starts with "Call local emergency services
  first... Follow dispatcher instructions." Call 911 for severe bleeding,
  not breathing, suspected poisoning with trouble breathing, or heat/cold
  emergencies.
- **Scenarios**: bleeding, choking, CPR, poisoning, seizure, hypothermia and
  frostbite. Every step and every get-help line cites an official source
  (MedlinePlus, American Red Cross, American Heart Association, Poison Help,
  CDC, NWS). No drug doses and no unsourced steps.
- **Voice**: local speech only. With no local engine it prints the step and
  says speech is unavailable. Voice commands only move through the current
  scenario; they never diagnose. `listen` uses a local microphone recognizer.
- **Limits**: general guidance only, not a substitute for hands-on training or
  local emergency services. Reading or hearing steps is not the same as an
  accredited CPR or first aid course. OffGrid never diagnoses.

## 29. Dream journal and sleep coach: `offgrid sleep`

Local dream notes, sleep logs and sourced sleep guidance.

```console
offgrid sleep dream-add --title "River" --text "I dreamed of a river." --tag water
offgrid sleep dream-search river
offgrid sleep sleep-add --date 2026-12-20 --hours 7.5 --quality 4
offgrid sleep summary
offgrid sleep coach
offgrid sleep habits
```

- **Local and private**: stored in `.offgrid/field/sleep.json`, unencrypted
  and never uploaded. Keep the device private and copy the state file if you
  want a backup.
- **Sleep coach**: NHLBI recommends 7 to 9 hours a night for adults and CDC
  says at least 7 hours. If your logged average is below 7 hours, a warning
  lists sourced healthy sleep habits: steady bed and wake times, quiet hour
  before bed, less bright light and intense exercise before bed, no heavy
  meals close to bedtime, and no nicotine or caffeine.
- **Stop line**: talk to a doctor if sleep problems affect your daily
  activities. A 1 to 2 week sleep diary can help; chronic insomnia is trouble
  falling or staying asleep at least 3 nights a week for 3 months or longer
  (NHLBI).
- **Not a diagnosis**: this is general guidance, not medical advice or a
  medical record.

## 30. Grandma's Guardian Angel: `offgrid angel`

A consent-based local companion monitor with routine baseline learning,
multi-signal agreement and a gentle voice check before any escalation.

```console
offgrid angel setup --person Grandma --consent --contacts "Jane 555-0100, Sam 555-0101"
offgrid angel add-signal --signal hall_motion --kind motion --zone hall
offgrid angel add-signal --signal front_door --kind door --zone hall
offgrid angel observe --signal hall_motion --active yes --routine yes --at 2026-12-20T10:00:00Z
offgrid angel observe --signal hall_motion --active yes --routine no --at 2026-12-21T02:05:00Z
offgrid angel observe --signal front_door --active yes --routine no --at 2026-12-21T02:05:30Z
offgrid angel check
offgrid angel acknowledge --check-id CHECK_ID
offgrid angel disable
```

- **Consent and privacy**: setup and monitoring need explicit consent, and
  `disable` revokes it. Signals are event metadata only. No images or audio
  are stored. Data stays local and unencrypted, so keep the device private.
- **No private-space cameras**: a camera signal in a private zone (bathroom,
  bedroom, toilet, shower, dressing area, restroom) is refused. A camera in a
  shared zone is a metadata event only and stores no image. OffGrid does not
  run a camera model or claim fall detection.
- **Baseline learning**: routine samples build an hour-of-day baseline. It
  needs at least five routine samples per signal and a routine-active sample in
  the same 2-hour bucket. An unknown baseline never raises an alert.
- **Multi-signal agreement**: one unusual signal gives a notice only. Two or
  more distinct unusual signals within the agreement window open a gentle
  voice check. A local speaker callback speaks it; with no local voice the
  tool says so honestly.
- **Before escalation**: the check waits for its grace period. Acknowledging
  that the person is okay cancels escalation.   After the grace period, OffGrid
  marks the check for a person to call and lists the contacts you saved with
  `--contacts`. It sends no messages automatically and never claims anyone was
  contacted. If the person is not okay, call them and call local emergency
  services when needed.
- **Limits**: this is a helper, not a medical alert or emergency service.
  Falls are common and serious for older adults, and falls can be prevented;
  talk with a doctor about fall risk (CDC). Keep a family communication plan
  (Ready.gov). Sources: CDC, MedlinePlus, Ready.gov, CDC CO guidance.

## 31. Time Machine for Your Land: `offgrid land-time`

Local event capture with on-device NPU tagging hooks, routine event cycling
and voice search over metadata only.

```console
offgrid land-time enable --consent
offgrid land-time capture "Dawn rain" --place "east field" --tag rain --routine yes
offgrid land-time capture "Gate open" --media gate.jpg --tag gate
offgrid land-time search rain
offgrid land-time voice-search --heard "east field"
offgrid land-time cycle --keep 100
offgrid land-time list --include-archived
offgrid land-time disable
```

- **At capture**: a local NPU tagger callback labels an event when one is set
  up. With no tagger, the event is saved with an honest unavailable message and
  only owner tags. Nothing goes to the cloud. No real NPU was tested, and
  OffGrid makes no face or identity claims.
- **Media copies**: owner media is copied into `.offgrid/field/landtime/media/`
  with SHA-256. The original is untouched.
- **Routine cycling**: after capture, old routine events are moved from the
  active list into `.offgrid/field/landtime/archive.jsonl`. If the active list
  reaches its 2,000-event cap, the oldest metadata is also appended to that
  archive before the list is trimmed, so no event is dropped. Non-routine
  events stay active. Archived metadata and owner media are never deleted.
- **Voice search**: a local speech recognizer callback provides the query, or
  you type the heard words. No local recognizer gives an honest message. The
  search reads event metadata only; it never opens or uploads media.
- **Consent**: capture is off by default and needs explicit consent; `disable`
  revokes it.

## 32. Convoy Telepathy: `offgrid telepathy`

Mesh positions, short status and pins over the existing convoy pairing and
radio kit, with store-and-forward and an honest last-heard display.

```console
offgrid convoy create "Camp Convoy"
offgrid telepathy share position --on --consent
offgrid telepathy share status --on --consent
offgrid telepathy share pin --on --consent
offgrid telepathy position --lat 40.0 --lon -105.0
offgrid telepathy send-status "At the north gate" --state ok
offgrid telepathy send-pin "Water point" --lat 40.01 --lon -105.01 --note "hand pump"
offgrid telepathy receive
offgrid telepathy peers
offgrid telepathy pins
offgrid telepathy flush
offgrid telepathy status
# Two local rigs can use one shared radio file for testing or a local bridge:
offgrid telepathy position --lat 40.0 --lon -105.0 --radio /path/radio.jsonl
```

- **Same kit**: Telepathy reuses the `offgrid convoy` pairing, channel key,
  encrypt-then-MAC envelope and local radio transport. It does not create a
  second pairing or new crypto. This rig must be in a convoy first. Messages use
  `tp-` envelope kinds so they do not collide with convoy alerts and location.
  The default local radio file is inside the workspace; `--radio PATH` lets two
  paired workspaces share one radio file for a local test or bridge.
- **Consent and shares**: position, status, pin, town and road sharing start
  off. Turning one on needs `--consent`; turning it off needs no consent and
  drops queued outbox messages of that kind. The rig still relays valid peer
  messages of that kind while the radio runs, and queued relay rows are kept.
  `road-report` uses the `road` kind for its encrypted report sharing.
- **Store-and-forward**: if the radio is unavailable, a message is saved in the
  local outbox and can be sent later with `flush`. A peer that receives a new
  message relays it up to three hops. Duplicate message IDs are ignored, relay
  loops stop at the hop limit, and bad MACs, tampering and replays are rejected.
- **Honest last-heard**: `last heard` is the last valid radio packet received
  from that rig, not live location. Times show `just now`, `N min ago` or
  `unknown`, and stale times add `- may be old` after 5 minutes. OffGrid never
  predicts or extrapolates a position. Coverage depends on radios in range;
  delivery is not promised.
- **Pins**: a pin is a peer report with a last-heard time and is marked
  `verified by OffGrid: no`. OffGrid did not verify the place or pin.

## 33. Blackout Town Square: `offgrid blackout`

A neighborhood blackout board on the same mesh kit, with a one-button blackout
report and practice drills.

```console
offgrid convoy create "Oak Street"
offgrid blackout share --on --consent
offgrid blackout press --text "Power out on Oak Street" --need water
offgrid blackout post --event offer --text "Hot soup at 12 Oak"
offgrid blackout receive
offgrid blackout board
offgrid blackout drill-start "Fall drill" --scenario "two hour outage"
offgrid blackout post --event status --text "drill check" --drill
offgrid blackout drill-end
offgrid blackout resolve
offgrid blackout safety
# Shared local radio file for multi-rig testing or a local bridge:
offgrid blackout board --radio /path/radio.jsonl
```

- **Same kit**: Town Square builds on `offgrid telepathy` and the existing
  convoy pairing and radio. Town sharing starts off and needs `--consent` to
  turn on. A post is a neighbor report, not verified by OffGrid and not an
  emergency service. False alarms waste neighbors' time.
- **Blackout button**: `press` records and sends one blackout report with
  optional text, needs and offers, and marks the blackout active on this rig.
  `resolve` sends a resolved notice and clears it. If the radio is offline, the
  post is queued for store-and-forward and the message says so. `flush` retries
  queued posts and updates this rig's board entry to sent when it goes out.
  `--radio PATH` uses one shared local radio file between paired workspaces.
- **Board**: `board` merges this rig's posts with neighbor posts, with honest
  last-heard times and `verified by OffGrid: no`. Drill posts are hidden unless
  `--include-drill` is given. No live or predicted claims are shown.
- **Drills**: `drill-start` tags drill traffic and shows a drill warning.
  `drill-end` saves the drill summary to history; history is never deleted.
  During a drill, real blackout, need, offer and help reports are refused so
  practice traffic cannot mix with real requests. End the drill first.
- **Safety**: keep the fridge and freezer closed, throw out food at 40 F for
  two hours or more, use generators only outdoors at least 20 feet from doors,
  windows and attached garages, plug appliances directly and never into a wall
  outlet or house wiring, use an electrician for a transfer switch, and keep
  working CO detectors on every level. Never burn a gas stove or oven for
  heat. Stay away from downed lines and never walk or drive into floodwater.
  Call local emergency services for fire, a downed line, a medical emergency or
  suspected CO poisoning. Sources: Ready.gov, American Red Cross, CDC, CPSC.

## 34. House That Heals Itself: `offgrid house-heal`

Detect, reroute, guide and verify a home fault, with photo-recorded parts swaps.

```console
offgrid house-heal detect "Power is out" --zone kitchen
offgrid house-heal reroute --incident INCIDENT_ID --option generator
offgrid house-heal guide --incident INCIDENT_ID
offgrid house-heal step-done --incident INCIDENT_ID --step 1
offgrid house-heal swap-add --incident INCIDENT_ID --name "Battery module" --before before.jpg --after after.jpg --confirm
offgrid house-heal verify --incident INCIDENT_ID --checks-confirmed --swap-id SWAP_ID
offgrid house-heal list
offgrid house-heal safety
```

- **Detect**: gas, CO, fire and smoke are critical stop-and-get-help hazards.
  The only steps are to get everyone out, call local emergency services or the
  utility from a safe place, use no flames or switches, and wait for
  professionals. Electrical faults also stop for a qualified electrician or
  utility. OffGrid never gives DIY gas or mains wiring steps.
- **Reroute**: safe choices include battery power for critical loads, an
  outdoor generator at least 20 feet from doors, windows and attached garages
  with appliances plugged directly into it, stored water, or a warming or
  cooling center. Unsafe choices such as backfeed, plug-into-wall, gas oven
  heat, charcoal indoors or bypass are refused. OffGrid does not perform
  physical switching or rerouting; it records the plan.
- **Guide**: ordered owner steps with safety and stop lines. Each step can be
  marked done. Steps never include backfeeding, bypassing safety devices or
  gas or mains work. Stop if conditions worsen or you are unsure.
- **Photo-verified swaps**: `swap-add` copies and hashes a before photo and an
  after photo, leaving originals untouched. Two paths with the same photo
  contents are refused. The swap is `photo-verified` only when both photos are
  recorded and the owner confirms with `--confirm` that the after photo shows
  the new part. OffGrid does not analyze photos and does not judge whether the
  work is safe.
- **Verify**: owner checks are recorded, not a safety certification. All guide
  steps must be marked done, and a safe reroute must be recorded first for every
  fault except gas, CO, fire and smoke. Gas, CO, fire, smoke and electrical
  incidents also need a qualified professional sign-off before they can be
  marked owner-verified. A repair with a swap needs a photo-verified swap. The
  status is `verified_owner_recorded`.
- **Safety sources**: Ready.gov, American Red Cross, CDC, CPSC, USFA and OSHA.

## 35. Shade & Shelter Designer: `offgrid shade`

Approximate offline sun position, shadow length and passive cooling design.

```console
offgrid shade sun --lat 40 --lon -105 --date 2026-06-21 --time 19:00
offgrid shade shadow --lat 40 --lon -105 --date 2026-06-21 --time 16:00 --height-ft 8 --utc-offset -6
offgrid shade design "South porch" --lat 40 --lon -105 --opening south --overhang-ft 2
offgrid shade list
offgrid shade safety
```

- Sun position uses a simple solar formula (declination and hour angle), with
  no weather feed, cloud data or site survey. It is for shade planning only,
  not navigation or solar-panel engineering. Night returns `is_day: false` and
  a zero sun shadow. `--time` is local clock time. The default
  `--utc-offset 0` treats it as UTC, so add your zone offset for other places.
  `design` always evaluates summer and winter at local solar noon
  (`12:00 - longitude / 15 + utc offset`), not at clock noon, and reports that
  time as `solar_noon_local`.
- Designs compare summer and winter noon sun and give general passive cooling
  tips: shade west and south openings, use cross-ventilation when safe, close
  shades during hot days, and never use a fuel generator or stove indoors.
- Safety covers heat illness risk, higher-risk people, never leaving people or
  pets in parked cars, and safe cold-weather heating. Sources: NWS, Ready.gov.

## 36. Gray Water Guardian: `offgrid graywater`

Safe reuse planner for gray water, with local-rule honesty.

```console
offgrid graywater source-add "Shower" --kind shower --gallons 20
offgrid graywater use-add --source SOURCE_ID --use subsurface_irrigation --days-stored 0.5 --local-checked
offgrid graywater rules
offgrid graywater status
```

- Gray water comes from showers, bathtubs, bathroom sinks, laundry and
  dehumidifiers. Toilet water is blackwater, and kitchen sink and dishwasher
  water are excluded from gray water. Unknown sources are blocked from reuse.
- Drinking, edible gardens, above-ground spray and toilet flushing are always
  refused. Subsurface irrigation and ornamental use require a recorded local
  rule check. Ornamental use needs at least filtration. Untreated water stored
  more than 24 hours is refused, following the EPA reuse guidance.
- `rules` states clearly that OffGrid does not know your state or local rules
  or plumbing code, that rules vary, and that you must check the local health
  department or building authority. Nothing here is a permit or approval.
  Sources: EPA WaterSense, CDC, Ready.gov, NWS.

## 37. Animal Track & Sign ID: `offgrid tracks`

Offline comparison of observed tracks and sign with a local field guide.

```console
offgrid tracks catalog
offgrid tracks identify --toes 5 --claws yes --size-in 2.0
offgrid tracks identify --habitat "woods" --scat "berries" --sign "scratch marks"
offgrid tracks photo-add --label "Muddy bank print" --photo print.jpg
offgrid tracks safety
```

- The local catalog has 13 common North American animals with track shape,
  toes, claws, size range, gaits, scat, signs, habitat and safety notes.
- Results are **possible matches only**. OffGrid does not see the track, cannot
  confirm the animal, and does not analyze photos. Photos are copied and
  hashed as owner references only.
- Wildlife safety: keep distance, never approach sick, injured or dead wildlife
  or animals active at night seen during the day, call animal control, and wash
  bites or scratches with soap and water then seek medical care urgently.
  Sources: CDC rabies, Ready.gov, MedlinePlus.

## 38. Emergency Shelter Builder: `offgrid shelter`

Plan a temporary scavenged-material shelter and record owner safety checks.

```console
offgrid shelter create "Tarp lean-to" --exposure wind --occupants 2 --zone yard
offgrid shelter material-add --shelter SHELTER_ID --name "Tarp" --kind tarp --quantity 1
offgrid shelter plan --shelter SHELTER_ID
offgrid shelter check --shelter SHELTER_ID --key materials_inspected --pass
offgrid shelter verify --shelter SHELTER_ID --owner-confirmed
```

- **Build order priority**: this was the first round-nine tool built.
- A scavenged lean-to or tarp shelter is temporary weather protection only.
  It is never a tornado, hurricane or earthquake safe room. OffGrid cannot
  certify structural safety or calculate load ratings. For high wind or
  tornado warnings, go to a small interior windowless room on the lowest level
  of a sturdy building, or a FEMA safe room or ICC 500 storm shelter.
- Material hazards: sheet metal has sharp edges and must never be overhead
  unsecured; blocks and bricks are heavy and must not be stacked overhead or
  above sleep areas; wood and pallets bring splinters and nails, and treated
  wood must not be cut or burned casually; tarp and rope bring wind uplift and
  strangulation loops. Inspect unknown materials for rot, nails, sharp edges,
  contamination and insects.
- Flood exposure warns to move to higher ground and never enter floodwater.
  Cold and heat exposures warn about safe heating and cooling. Never use a gas
  stove, oven, charcoal grill or generator indoors for heat. Generators stay
  outdoors at least 20 feet from doors, windows and attached garages and are
  never plugged into house wiring.
- Verification needs all owner checklist keys passed plus `--owner-confirmed`.
  Success is `owner_recorded_ready` and says OffGrid did not inspect the site
  and cannot certify it. Sources: Ready.gov, Red Cross, CDC, CPSC, NWS.

## 39. Medication Reminder & Refill Prophet: `offgrid meds`

Local medicine list, supply forecast and storage warnings.

```console
offgrid meds add "Blood pressure" --times-per-day 2 --quantity 10 --lead-days 7 --storage refrigerate
offgrid meds take MED_ID --amount 1
offgrid meds forecast --today 2026-12-22
offgrid meds storage
offgrid meds safety
```

- Tracks only what the owner enters: dose text, times per day, quantity and
  optional refill and expiry dates. Forecast days left = quantity divided by
  the owner-entered daily rate, rounded down, with the run-out date marked as
  an estimate. Low supply compares days left with the owner's lead days.
- Alerts cover low supply, refill soon, expired, expires within a 30-day
  planning window, and storage. Storage warnings follow FDA guidance: keep
  medicines up and away from children in a cool dry place, avoid car heat and
  cold, refrigerate or freeze only as labeled, and ask a pharmacist about any
  expired or improperly stored medicine.
- OffGrid does not give medical advice, does not tell you to stop or change a
  dose, does not order refills, and sends no messages or reminders. Talk to a
  pharmacist or clinician. For suspected poisoning call Poison Help; for severe
  symptoms call local emergency services. Medication data is sensitive, stays
  local and unencrypted, and is never uploaded. Sources: FDA, Poison Help,
  MedlinePlus.

## 40. Community Fridge/Freezer Commons: `offgrid commons`

Shared fridge, freezer and pantry inventory with temperature and outage logs.

```console
offgrid commons unit-add "Church fridge" --kind fridge --location hall
offgrid commons temp UNIT_ID --temp 42
offgrid commons power-out UNIT_ID
offgrid commons power-back UNIT_ID --hours 5 --half-full
offgrid commons item-add --unit UNIT_ID --name "Soup" --quantity 5
offgrid commons take --item ITEM_ID --who Sam --quantity 1
```

- Safe temperatures: refrigerator at 40 F or below and freezer at 0 F or
  below. Logging a higher temperature raises a sourced warning.
- During a power outage: keep doors closed. Fridge food is safe up to 4 hours.
  A full freezer holds about 48 hours and a half-full freezer about 24 hours.
  Food held above 40 F for more than 2 hours should not be eaten. When in
  doubt, throw it out. Use appliance thermometers in both units.
- Inventory and claims keep a history; taking food reduces quantity and records
  who took it. There are no prices, money, checkout or payments. OffGrid does
  not inspect food and cannot guarantee it is safe. Commons data stays local
  and unencrypted. Call the local health department for local rules or
  foodborne illness concerns, and emergency services for severe symptoms.
  Sources: USDA FSIS, Ready.gov, CDC, NWS.

## 41. Roof & Leak Inspector: `offgrid roof`

Owner roof and leak log with ladder, fall and electrical stop lines.

```console
offgrid roof start "After storm" --areas roof,gutters,attic --weather dry --access ground
offgrid roof observe --inspection INSPECTION_ID --area roof --observation "missing shingles"
offgrid roof photo-add --inspection INSPECTION_ID --photo roof.jpg --area roof
offgrid roof safety
offgrid roof verify --inspection INSPECTION_ID --owner-confirmed
```

- Start warnings steer you off the roof in wet, icy, snowy or storm weather.
  Ladder access raises a ladder and fall warning. Check ladders before use,
  remove defective ladders, face the ladder when climbing, and use fall
  protection near unprotected roof edges. Stay away from power lines.
- Water near electrical wiring, a sparking outlet, smoke, burning, a sagging
  or bowed ceiling or suspected collapse is an urgent stop-and-get-help
  hazard. Do not touch water near electricity. Stay out and call a qualified
  electrician or local emergency services. If there is smoke or burning, get
  everyone out and call emergency services.
- Photos are copied and hashed with no image analysis. OffGrid cannot see the
  roof or judge structural safety. Verification requires every checklist item,
  owner confirmation and no urgent hazard, and is labeled
  `owner_recorded_checked`, never certified. Any later observation, photo or
  checklist change clears an earlier verification so it must be redone. Hire
  a qualified roofer for roof
  work or any height or electrical danger. Sources: OSHA ladder and fall
  protection rules, CDC, NWS, Ready.gov, Red Cross, MedlinePlus, USFA.

## 42. Water Witching Honest Edition: `offgrid water-witch`

Track real landscape groundwater clues and state the dowsing limits plainly.

```console
offgrid water-witch site-add "Lower field" --terrain valley --plants cottonwood --surface spring --wells "old well"
offgrid water-witch assess SITE_ID
offgrid water-witch dowsing-note
offgrid water-witch safety
```

- OffGrid does not use or score water witching, dowsing or pendulums. The
  `dowsing-note` action states that dowsing has no proven scientific basis and
  gives no guarantee of water at any spot. Apparent case histories are often
  explained by shallow groundwater being common in many places.
- The site clue notebook records only real indicators from USGS guidance:
  valleys and low ground are more likely than hills to hold shallow
  groundwater; springs, seeps, swamps and lakes show some groundwater but not
  necessarily large quantity or usable quality; water-loving plants such as
  cottonwoods or willows in arid regions suggest shallow to moderate water;
  and existing well records are valuable. A clue count is a clue tally only,
  never a probability or drilling recommendation.
- Locating depth, quantity and quality needs hydrologic, geologic and
  geophysical study and testing. Hire a qualified well driller or hydrologist
  and call the local utility locate service before any digging. Never drink
  untreated groundwater; test it and treat it if unsure. Sources: USGS, CDC,
  Ready.gov.

## 43. Child Explorer Mode: `offgrid explorer`

Parent-consented, parent-visible local quest log for kids.

```console
offgrid explorer setup-child "Mia" --age-band 6-8 --parent Sam --consent --boundaries "Stay in the yard"
offgrid explorer quest-add --child CHILD_ID --title "Leaf hunt" --step-text "Find three leaves" --step-text "Put them back" --parent Sam
offgrid explorer quest-tick QUEST_ID --step 1
offgrid explorer quest-approve QUEST_ID --parent Sam
offgrid explorer child-view CHILD_ID
offgrid explorer parent-log --child CHILD_ID
```

- A parent or guardian must give explicit consent with `--consent` to set up a
  child. Disabling a child keeps all records and revokes active quests.
  Re-enabling needs consent again.
- Quests are short local activity checklists, parent-written or generic
  observation prompts. There is no curriculum, lesson, quiz, chat, ads,
  location tracking, external link or contact with strangers.
- A quest is not done until every step is ticked and a parent approves it with
  a parent label. Parent notes and the parent log are visible only in the
  parent view; the child view excludes parent notes and other children. The
  local parent label is not a secure login. OffGrid is not a babysitter or
  location tracker; a parent must supervise and set boundaries.
- Safety covers a family meeting place and emergency contacts, trusted adults,
  calling local emergency services, avoiding wildlife, water, tools, roads,
  fires and unknown people, heat and cold, untreated water and poison help.
  Child names and notes stay local and unencrypted. Sources: Ready.gov, NWS,
  CDC, Poison Help, MedlinePlus.

## 44. Town Run Optimizer: `offgrid town-run`

Local errand list and nearest-neighbor stop order from owner-entered positions.

```console
offgrid town-run home-set "Home" --x 0 --y 0
offgrid town-run stop-add "Store" --x 3 --y 0 --minutes 10 --window-close 17:00
offgrid town-run stop-add "Post office" --x 1 --y 1 --minutes 5
offgrid town-run plan --start 09:00 --max-minutes 120
offgrid town-run stop-done STOP_ID
```

- OffGrid has no maps, traffic feed, road data or GPS. Coordinates are
  owner-entered grid points, not real road distances. The plan is a
  nearest-neighbor heuristic, not a guaranteed fastest or shortest route.
- Stops can carry a priority from 1 to 5, a service time, and an optional
  same-day time   window. A stop must finish its service time before the window closes, not
  only arrive before it. Arrival and departure times are clock estimates from
  owner-entered minutes and distance, not traffic predictions. Stops that
  cannot fit within `--max-minutes` or their window go to `unscheduled` with a
  reason. Done stops are skipped but kept in history.
- There are no prices, fuel costs, store inventory, checkout or payments.
  Park before using the device. Check weather and roads; never walk or drive
  into floodwater. This is not an emergency response tool; call local
  emergency services for emergencies. Sources: NWS, Ready.gov.

## 45. Mesh Internet From Nothing: `offgrid mesh-internet`

Local mesh keys, routes, store-and-forward bundles and abuse controls, built
first in the round-ten Tier 2 queue.

```console
offgrid mesh-internet configure "Block mesh" --mode store_and_forward --max-hops 4
offgrid mesh-internet key-create "Sam"
offgrid mesh-internet peer-add --name "Relay" --role relay --key-id KEY_ID --consent
offgrid mesh-internet route-add library --via PEER_ID --hops 2
offgrid mesh-internet bundle-publish "Seed list" --body "Tomato and bean seeds at the hall." --peer PEER_ID
offgrid mesh-internet report-add --bundle BUNDLE_ID --reporter Sam --reason spam --category spam
```

- Local access keys use `ogm-` random values. OffGrid returns a new key once,
  stores only a salted PBKDF2 hash and never logs or shows it again. Peer
  records need explicit consent. Revoking or blocking a peer disables routes
  through that peer and keeps all records; blocking quarantines that peer's
  bundles. Nothing is deleted. Unblock first, then use `peer-reconsent
  --consent` to record new consent; pass `--key-id` with a new key if the old
  key was revoked.
- Routes are local relay plans. Bundles need an active route to a named target.
  Per-peer quotas limit bundle floods. Reports are owner actions; they suggest
  blocking and, for malware or illegal content, reporting to CISA and local
  authorities. OffGrid never forwards suspect content.
- `status` can show Convoy radio pairing from an earlier round. It reports the
  convoy name and marks the channel key as `[hidden]`; the raw key is never
  printed or written to mesh state.
- OffGrid has no internet gateway, radio driver, anonymity service or security
  audit. There are no prices or cloud calls. Use strong unique keys, keep
  device software updated, use WPA3 Personal or WPA2 AES only, disable remote
  management, WPS and UPnP, and keep admin access physical. For immediate
  danger call local emergency services; report cyber incidents, phishing,
  malware and vulnerabilities to CISA. Sources: CISA, FTC.

## 46. Garden That Feeds You: `offgrid garden`

Owner-entered harvest forecast and preservation safety planner.

```console
offgrid garden add-planting "Green beans" --planted 2026-05-01 --days 70 --window-days 7
offgrid garden forecast --as-of 2026-07-05
offgrid garden harvest-add --planting PLANTING_ID --quantity 5 --unit lb
offgrid garden harvest-summary
offgrid garden preserve-plan --produce "Green beans" --method can --acidity low --equipment pressure_canner --tested-recipe
```

- Harvest dates come only from the owner-entered planting date, days to
  maturity and window. There is no crop database, weather feed or soil sensor.
  Harvest totals are grouped by unit and have no prices. A planting with a
  logged harvest is marked `harvested` and is not reported overdue. Record
  limits refuse a new write instead of dropping old records.
- Canning low-acid food is allowed only with a pressure canner and a tested
  recipe. A boiling water canner, water bath or electric multi-cooker for
  low-acid food is refused with a botulism warning. Unknown acidity is refused.
  High-acid canning needs a tested recipe and a water bath or pressure canner.
  The steps include boiling home-canned tomatoes and all low-acid home-canned
  foods for 10 minutes below 1,000 feet, with 1 extra minute per 1,000 feet of
  elevation, and never tasting suspect food.
- Freezing gives warnings for cooling food promptly, refrigerating leftovers
  within 2 hours (1 hour above 90 F), keeping the freezer at 0 F or below,
  keeping doors closed during an outage, and discarding food above 40 F for
  2 hours or when in doubt.
- Drying, root cellaring and fermenting need a tested recipe. Unsupported
  methods are refused. Never eat leaking, bulging, swollen or damaged cans or
  jars, or food that spurts, foams, looks or smells bad. For signs of botulism
  such as trouble swallowing or breathing, blurred vision or weakness, call
  local emergency services at once. Sources: CDC, USDA FSIS, NWS, Ready.gov,
  EPA.

## 47. Swarm Mapping and Coordination: `offgrid swarm`

Local team grid mapping first, then sequential and coordinated task plans.

```console
offgrid swarm map-create "Oak Street" --cols 4 --rows 4
offgrid swarm cell-mark MAP_ID --row 0 --col 1 --cell-status hazard --label "Downed wire"
offgrid swarm task-add --map MAP_ID --label "Check porch" --row 1 --col 1 --priority 3
offgrid swarm unit-add "Sam" --role searcher --consent
offgrid swarm plan-sequential --map MAP_ID --unit UNIT_ID
offgrid swarm plan-coordinated --map MAP_ID --units UNIT_A,UNIT_B
offgrid swarm task-complete TASK_ID --unit UNIT_ID --outcome done
```

- Mapping comes first: a rectangular grid with cell states (unknown, searched,
  cleared, needs_help, hazard, safe, blocked) and markers. Tasks cannot target a
  hazard or blocked cell.
- Units are people or phones, not drones or robots. Each unit needs explicit
  consent. Revoking consent releases that unit's active tasks back to open;
  restoring consent needs consent again. Nothing is deleted.
- Sequential mode allows one active task per map; the next call waits until
  the active task is finished or released. Coordinated mode gives each
  consenting available unit one task, never assigns the same task or cell to two
  units, skips busy units, never assigns a cell that already has an in-progress
  task, and reports conflicts. Tasks end as done, blocked or
  needs_help; needs_help marks the cell and shows the stop-and-get-help alert.
- OffGrid does not control hardware, track live locations, call emergency
  services or guarantee a rescue. Real searches are led by trained emergency
  responders. Never enter floodwater, downed lines, smoke, fire, gas or unsafe
  structures. Sources: Ready.gov, NWS, CDC, Red Cross, MedlinePlus, OSHA.

## 48. Guardian Overwatch MVP: `offgrid overwatch`

Consent-based check-in beacons, inactivity windows and last-known place labels.

```console
offgrid overwatch person-add "Pat" --consent --interval 60 --grace 15 --contact Sam --last-known Kitchen
offgrid overwatch beacon PERSON_ID --location "Kitchen table"
offgrid overwatch check
offgrid overwatch last-known PERSON_ID
offgrid overwatch contact-plan PERSON_ID
offgrid overwatch drone-note
```

- A person needs explicit consent. Revoking consent stops monitoring and keeps
  the record and history; restoring it needs consent again. Beacons update
  `last_beacon_at` and an optional owner-entered place label. OffGrid uses no
  GPS, no live tracking and no automatic calls or messages. A real person must
  check on the contact.
- `check` reports `ok`, `inactivity_watch` after the interval, and `overdue`
  after the interval plus grace. Watch and overdue alerts include the hazard,
  how to spot it, a safe procedure, a stop-and-get-help line and sources, and
  report `messages_sent: 0`. A missed beacon does not prove an emergency.
- **Drone later, legal now**: this MVP does not control drones. `drone-note`
  gives FAA legal notes: register drones 250 grams (0.55 pounds) or more, take
  TRUST and carry proof, stay in visual line of sight or use a co-located
  observer, give way to aircraft, get FAA authorization in controlled airspace,
  fly at or below 400 feet in Class G, broadcast Remote ID when required, and
  never endanger people or airspace. Work flights need Part 107 and flying more
  than one drone at once needs a waiver. Check local privacy laws. Any
  `drone-command` request is refused; call local emergency services for an
  emergency.
- `radio_status` can show Convoy pairing from an earlier round with the channel
  hidden. For a fall, trouble breathing, chest pain or sudden confusion, call
  local emergency services and do not wait for an app. Sources: Ready.gov, CDC,
  MedlinePlus, Poison Help, NWS, FAA, FCC.

## 49. Wi-Fi Sensing Research Track: `offgrid wifi-sensing`

Research notebook for calibration logs, unverified events and false-alarm honesty.

```console
offgrid wifi-sensing study-enable "Living room" --space "Living room" --consent
offgrid wifi-sensing calibrate --study STUDY_ID --label empty --baseline 1 --variance 0.2 --samples 5
offgrid wifi-sensing calibration-status --study STUDY_ID
offgrid wifi-sensing event-log --study STUDY_ID --kind motion --observed 0.8 --threshold 0.5
offgrid wifi-sensing feedback --event EVENT_ID --outcome false_alarm
offgrid wifi-sensing summary --study STUDY_ID
offgrid wifi-sensing claims-check --text "fall monitor"
```

- OffGrid does **not** access Wi-Fi radios, capture CSI, change firmware, control
  routers or detect people. Readings and events are owner-entered or injected
  notes only. This is not a working sensor.
- A study needs explicit consent for the people in the space. Disabling it
  stops calibration and event logging, and restoring it needs consent again.
  At least three calibration runs is an owner-set minimum, not proof of
  accuracy. Every event is marked unverified. False-alarm rate comes only from
  owner feedback (`real` or `false_alarm`; `unsure` is excluded) and does not
  validate the system.
- No medical claims: motion and presence research only. A fall, breathing,
  heart, vital, sleep, seizure, diagnosis or medical request is refused before
  anything is   stored, with a plain statement that OffGrid does not detect
  medical conditions and cannot replace a medical device or emergency call.
  Matching uses whole words, so ordinary words such as rainfall, falling,
  healthy or hearth are not treated as medical claims.
- Wi-Fi sensing can reveal occupancy and movement. Get consent, use no cameras
  or microphones, and keep data local and unencrypted. NIST describes Wi-Fi
  sensing as active research and standards work, not a diagnosis. The FCC
  requires wireless devices to meet RF exposure guidelines; SAR limit is
  1.6 W/kg averaged over 1 g at or below 6 GHz, with power density above
  6 GHz. For a fall, breathing trouble or emergency, call local emergency
  services and check on the person; do not wait for Wi-Fi data. Sources: NIST,
  FCC, CDC, MedlinePlus, Ready.gov.

## Round-eleven priority-five follow-ups

Ten local, offline tools follow the same guardrails: no account, API key,
telemetry, cloud call, upload, price, checkout or deletion. Each has a full
safety block with why, recognition, safe procedure, stop line and verified
official sources, and each keeps owner records in local state.

```console
offgrid ice-load [site-add|reading-add|acknowledge|list|show|status|safety|sources]
offgrid laundry [machine-add|machine-list|reserve|reserve-cancel|reserve-done|reserve-revoke|reservation-list|export|status|safety|sources]
offgrid road-report [share|stale-set|report|receive|flush|board|status|safety|sources]
offgrid heritage [elder-add|elder-list|elder-revoke|elder-reconsent|demo-add|demo-list|demo-show|demo-withdraw|export|status|safety|sources]
offgrid battery-watch [pack-add|pack-list|reading-add|acknowledge|history|status|safety|sources]
offgrid tank-coach [tank-add|tank-list|plan|history|status|safety|sources]
offgrid neighbor-skills [neighbor-add|neighbor-list|neighbor-revoke|neighbor-reconsent|map|export|status|safety|sources]
offgrid migration [plan-add|plan-list|plan-show|checklist-set|plan-close|status|safety|sources]
offgrid scrap-metal [item-add|item-list|identify|cut-plan|status|safety|sources]
offgrid night-power [load-add|load-list|load-disable|mode-enable|mode-disable|plan|history|status|safety|sources]
```

- `ice-load` estimates roof snow load only from owner-entered snow water
  equivalent using NWS guidance (5.2 lb per square foot per inch of water).
  It uses a roof limit only when the owner enters one, flags sagging, cracks,
  sticking doors, creaking, leaks, ice dams and icicles, and tells the owner
  to stay off snowy or damaged roofs. Recorded critical and ice-edge alerts
  stay open on the site until `offgrid ice-load acknowledge --site SITE_ID`;
  a later plain reading does not clear them. It is not a structural
  inspection or weather service.
- `laundry` records shared machines and owner-consented slots with overlap
  checks. It has no prices or payments, does not inspect machines or laundry,
  and teaches hand washing, full drying, bleach safety and mold prevention.
  A person can withdraw their name with `reserve-revoke`; the slot record
  stays with a withdrawn label and history is kept. It is separate from the
  food commons. `export --format text|html --out PATH` writes a local
  printable copy of active slots only, refuses to overwrite a file and
  escapes all text in HTML.
- `road-report` records local trail and road reports with condition,
  reporter confidence, observed time, send time, received time, stale flags
  and a future-time flag for clock mismatches. Sharing is off by default,
  needs explicit consent and needs a paired `offgrid convoy`. Shared reports
  use the Convoy Telepathy `road` kind: encrypted, authenticated envelopes
  that peers can relay. The local radio file simulates the radio link and
  holds only envelopes, not plain report text; the sending rig label is
  visible in the envelope header. No real Meshtastic radio has been tested. Telepathy owns the road report schema, received packet list, dedupe set and outbox; road-report keeps only its own local reports and settings. `flush` marks a report sent only when Telepathy confirms that message id was sent, never because an outbox row vanished. Turning sharing off drops queued sends and road relay rows, and stops this rig relaying peer road envelopes while road sharing is off; other message kinds keep their own relay behavior. `flush` sends nothing while sharing is off. A report that cannot be sent is queued and `report` exits with status 1 until a flush sends it. Every report, sent or received, ages into stale as time passes. Reports are unverified and OffGrid has no GPS or traffic feed. The received list refuses at its cap instead of trimming.
- `heritage` archives elder demonstrations as text only. An elder needs
  explicit consent with the consenting person named, and each demonstration
  needs consent. Revoking consent or withdrawing a demonstration hides it
  without deleting history. Hidden records show only an inactive marker in
  lists; the text stays in local state and returns if consent is renewed. It
  is not a lesson, quiz or certification. `export --format text|html --out
  PATH` writes a local printable copy of active consented elders and active
  demonstrations only, hides withdrawn or revoked content, escapes HTML and
  refuses to overwrite a file.
- `battery-watch` logs owner-entered pack temperatures and failure signs.
  It has no sensor or charger control, sets no temperature limit of its own,
  and flags hot, smoking, hissing, swelling or odor events with a get-out and
  call-emergency-services stop line. Critical alerts stay active after later
  normal readings until `battery-watch acknowledge --pack PACK_ID`; lists
  refuse at caps instead of trimming old records.
- `tank-coach` coaches only CDC cistern disinfection for treated public water:
  3 cups of unscented household bleach (5-9 percent sodium hypochlorite) per
  100 gallons, wait at least 12 hours, drain to a sanitary sewer, refill and
  flush. It refuses untreated or unknown water, missing label confirmation,
  missing treatment-unit isolation, reasons outside CDC guidance and volumes
  too small to give a measurable dose (a zero-cup plan). It does not test
  water or control equipment.
- `neighbor-skills` keeps an opt-in local neighbor skill list with area labels
  and optional short grid cells, not GPS. Consent needs the consenting person
  named and can be revoked; revoked records are hidden, not deleted, and show
  only an inactive marker in lists until consent is renewed. It does not
  verify identities or skills and warns against sending untrained people into
  hazards. `export --format text|html --out PATH` writes a local printable
  copy of consented non-revoked entries only, hides revoked content, escapes
  HTML and refuses to overwrite a file.
- `migration` stores seasonal move dates, household count and a checklist.
  It uses owner-entered dates and reports a phase for a chosen date, with no
  weather, maps, traffic, GPS or booking data.
- `scrap-metal` gives possible-match sorting from owner-entered color, magnet,
  spark and weight tests only, never proof. `cut-plan` gives safety coaching,
  not cutting settings, and refuses sealed containers, fuel, unknown contents,
  painted or coated hot work, suspected lead or asbestos risk, items whose
  recorded tests suggest lead (non-magnetic, heavy, dull gray and no sparks),
  torch cutting and a missing cutting method.
- `night-power` plans night load priorities against an owner-entered watt
  budget. Critical loads stay in the plan and over-budget warnings are plain.
  It switches no hardware, does not change `offgrid quiet` notification quiet
  hours and never silences alarms. Within the same priority, larger loads
  are chosen first; set the priority to change the order. The night window
  is checked in local time when `--at` is not given, and a saved plan note
  stays with the plan. Each `plan` saves a compact local snapshot up to a
  50-entry cap; `history` lists snapshots newest first and checks the current
  plan at the real local time (or `--at HH:MM`), showing whether the latest
  saved plan still matches current loads, budget and night window and whether
  the current plan fits. At the cap, planning still works and nothing is
  deleted or trimmed.

## Round-twelve follow-up batch

These local follow-ups keep the same guardrails: no account, API key, cloud
call, telemetry, upload, price, checkout, hardware control or deletion.

```console
offgrid field-alerts [status|safety|sources]
```

- `field-alerts` is one local read-only view of open Round 11 alerts: open
  ice-load alerts, open battery-watch alerts, stale road reports and road
  sends still queued or failed in the radio outbox. It shows each item with
  its stop line and never sends, acknowledges, changes or deletes records. An
  empty list does not prove a roof, battery or road is safe.
- Phone Field follow-ups: the phone Field page keeps its last cards and
  checklists for offline use, shows when the copy was saved, and warns that
  an offline copy older than 24 hours may be out of date. A revoked pairing
  clears the copy. The phone server is the single source for the Field asset
  version and cache name; the Android cache uses the bumped `offgrid-phone-v4`
  name. Control Center forms that act only by button clicks prevent Enter
  from reloading the page and clearing typed input. Real iPhone and Android
  checks remain manual steps in `docs/PHONE_FIELD_CHECKLIST.md`.
- Windows permission docs now match the code: OffGrid uses Windows security
  APIs for owner-only ACLs, not `icacls`. Troubleshooting labels `icacls`
  commands as manual recovery steps only.
- `field_mode` adds four printable safety sheets as checklists: cistern
  disinfection, battery fire and swelling, road and trail stop lines, and
  night-power steps. They appear automatically in printable field packets and
  the phone Field page. `checklist_plain_text` takes only the checklist id
  and never scans saved guides.
- `laundry`, `neighbor-skills` and `heritage` export printable local text or
  HTML copies of active visible records only, hide revoked or withdrawn
  content, escape HTML, refuse to overwrite files and use no network.

## Round-eleven Tier 2 continuations

These post-MVP follow-ups extend the five round-ten tools. They stay local and
offline, add no account, API key, telemetry, cloud call, upload, price,
checkout, hardware control or deletion, and reuse the verified sources already
listed for those tools.

### Mesh Internet: delivery receipts and failover report

```console
offgrid mesh-internet receipt-add BUNDLE_ID --peer PEER --status delivered|failed --note "handed over"
offgrid mesh-internet failover
offgrid mesh-internet failover Library
```

- `receipt-add` records an owner-entered receipt on a bundle that has a
destination. Status is `delivered` or `failed`. A quarantined bundle cannot get
a receipt, and only an active consented peer can confirm delivery. OffGrid
does not send the bundle or verify delivery; an unconfirmed bundle stays
`unconfirmed`. Receipts are kept and capped per bundle, never deleted.
- `failover` lists active and inactive routes with the reason each inactive
route is down, active consented peers, and bundles with no active route
(except quarantined or already delivered bundles). OffGrid does not reroute
automatically. Add a route through an active consented peer or wait for consent
again.
- Safety uses the same route and abuse blocks as round ten: do not ask a
stranger to relay private data, keep hop counts small, and report threats or
illegal content to local authorities or CISA.

### Garden: succession planting plan

```console
offgrid garden succession-plan "Green beans" --start 2026-05-01 --days 60 --interval-days 14 --rounds 4 --window-days 7 --as-of 2026-07-01
```

- Builds 1 to 24 staggered rounds from an owner-entered start date, days to
  maturity, interval, window and optional as-of date. Each round shows its
  planting date, harvest window, status (`scheduled`, `soon`, `due_now` or
  `window_passed`) and how many days its harvest window overlaps the previous
  round. It stores nothing and is a planning aid, not a crop calendar or
  tested planting guide. Check local frost, heat and weather yourself.
- Uses the same sourced harvest and preservation safety block as the round-ten
  garden tool, including botulism, heat, cold, flood and power-outage hazards.

### Swarm: local handoff brief

```console
offgrid swarm brief MAP_ID
```

- Prints one map's cell counts, open tasks in priority order, in-progress
  assignments with unit names, hazard or blocked cells, needs-help cells,
  consenting available units and markers. Open tasks in hazard or blocked cells
  are flagged and listed in `open_hazard_task_ids`. It reads state only and
  changes nothing.
- The brief is local only. OffGrid sends no messages, tracks no live locations
  and controls no drones or robots. Emergency services lead real searches.

### Guardian Overwatch: plan review and drill

```console
offgrid overwatch review
offgrid overwatch review Pat
offgrid overwatch drill Pat --now 2026-07-01T12:00:00+00:00
```

- `review` checks each profile for revoked consent, missing trusted contact,
  missing meeting place, missing last-known label, no beacon yet and late
  check-in. Late check-ins get the same stop-and-get-help alert as `check`,
  and the command exits with status 1 when an alert exists. `review --json`
  reports `ok: false` when an alert exists, like `check --json`. Nothing is
  sent and a gap is not proof of danger.
- `drill` simulates one check at a chosen ISO time for an active consented
  person. It reports the status and any simulated alert, marks
  `state_changed: false` and `messages_sent: 0`, and writes nothing. A revoked
  profile must give consent again before a drill.
- Drone control remains unimplemented; `drone-note` and the `drone-command`
  refusal are unchanged.

### Wi-Fi sensing: calibration drift and study report

```console
offgrid wifi-sensing drift-check --study STUDY_ID --tolerance 0.25
offgrid wifi-sensing report --study STUDY_ID
offgrid wifi-sensing report --study STUDY_ID --tolerance 0.25
```

- `drift-check` compares owner-entered calibration baselines and variances
  across runs. At least two runs are needed. A spread above the owner-set
  tolerance (default 0.25) gives a `drift_cue`; otherwise it reports
  `within_owner_tolerance`. This is not an accuracy standard or radio
  measurement. Events remain unverified.
- `report` combines calibration readiness, the drift cue, event and feedback
  counts, and the false-alarm rate from owner feedback only (unsure is
  excluded). It always reports `verified: false`, `medical_claims: false` and
  no radio or CSI access, and keeps the medical-claim refusal unchanged.

## Round-twelve Tier 2 continuations

A second post-MVP follow-up batch extends the same five round-ten tools and
keeps the review fixes above. These actions stay local and offline, add no
account, API key, telemetry, cloud call, upload, price, checkout, hardware
control or deletion, and reuse the verified sources already listed.

### Mesh Internet: peer quota report

```console
offgrid mesh-internet quota-report
offgrid mesh-internet quota-report Sam
```

- Lists each peer's active state, recent bundle count in the quota window,
  maximum, window hours and remaining bundles, and flags `AT LIMIT`. The
  report is read-only and sends nothing. Quotas limit bundle floods; they do
  not verify message content. `failover --destination all` or `broadcast` now
  treats the destination as no filter for both routes and stuck bundles.
- Uses the same abuse and route safety block as round ten.

### Garden: apply a succession plan

```console
offgrid garden succession-apply "Green beans" --start 2026-05-15 --days 60 --interval-days 14 --rounds 4
```

- Saves every round of a succession plan as a planting record in one write.
  If the rounds would pass the planting record limit, it refuses and changes
  nothing. Harvest dates stay estimates from owner-entered maturity days.
  Check local frost, heat and weather yourself.
- Uses the same sourced harvest and preservation safety block as the
  round-ten garden tool.

### Swarm: unit brief

```console
offgrid swarm unit-brief Sam
```

- Prints one unit's consent and active state, its in-progress tasks with map,
  cell, priority, note and cell status, and hazard or blocked cells on those
  task maps. A revoked unit shows as stopped with no active task. It reads
  state only and changes nothing.
- The brief is local only. OffGrid sends no messages, tracks no live locations
  and controls no drones or robots. Emergency services lead real searches.

### Guardian Overwatch: beacon history

```console
offgrid overwatch beacon-history Pat
```

- Lists one person's owner-entered beacons sorted by time stamp, with time,
  optional place label and note, the gap in minutes from the previous beacon,
  and a `LATE` flag when a gap is longer than the interval plus grace window.
  A gap is not proof of danger. It reads state only, uses no GPS and sends no
  messages.
- Uses the same sourced check-in safety block as the round-ten Overwatch tool.

### Wi-Fi sensing: review queue

```console
offgrid wifi-sensing needs-review
offgrid wifi-sensing needs-review --study STUDY_ID
```

- Lists owner events that still have no feedback, so the false-alarm rate is
  not built on skipped events. It is read-only, claims no radio or CSI access
  and keeps `verified: false` and `medical_claims: false`.
- Feedback notes now also refuse medical terms before anything is stored, with
  the same medical-claim refusal and safety block. Unsure feedback stays
  excluded from the false-alarm rate.

## Tests and limits

The focused tests run with:

```console
python3 -m unittest tests.test_field_health tests.test_field_digest \
  tests.test_field_guardian tests.test_field_safe_update tests.test_field_power \
  tests.test_field_voice tests.test_field_convoy tests.test_field_parts \
  tests.test_field_repair tests.test_field_cli tests.test_field_recycling \
  tests.test_field_translator tests.test_field_tool_ledger tests.test_field_weather \
  tests.test_field_greenhouse tests.test_field_medical tests.test_field_livestock \
  tests.test_field_seed tests.test_field_workshop tests.test_field_camp \
  tests.test_field_story tests.test_field_round5_cli \
  tests.test_field_sky tests.test_field_soil tests.test_field_sound \
  tests.test_field_water tests.test_field_survival tests.test_field_market \
  tests.test_field_interchange tests.test_field_quiet tests.test_field_first_aid \
  tests.test_field_sleep tests.test_field_round7_cli \
  tests.test_field_angel tests.test_field_landtime tests.test_field_telepathy \
  tests.test_field_blackout tests.test_field_househeal tests.test_field_round8_cli \
  tests.test_field_shade tests.test_field_graywater tests.test_field_tracks \
  tests.test_field_shelter tests.test_field_meds tests.test_field_commons \
  tests.test_field_roof tests.test_field_dowsing tests.test_field_explorer \
  tests.test_field_townrun tests.test_field_round9_cli \
  tests.test_field_meshnet tests.test_field_garden tests.test_field_swarm \
  tests.test_field_overwatch tests.test_field_wifisense \
  tests.test_field_round10_cli tests.test_field_round11 tests.test_field_round12 \
  tests.test_field_round11_priority5 tests.test_field_round13 \
  tests.test_field_round8_tools tests.test_field_drone_repeater
```

All sensor, valve, generator, convoy, voice, weather, greenhouse, livestock,
camp, sky, soil, sound, water, survival, quiet-hours, first aid, sleep,
Guardian Angel, land-time, mesh, blackout-board and house-recovery behavior in
these tests uses simulators and injected callbacks. No real hardware, NPU,
camera, microphone or radio has been tested. None of these tools replaces a
fuse, breaker, thermostat, smoke alarm, carbon-monoxide alarm, veterinarian,
qualified technician, electrician, utility, or local emergency services. The
medical vault has not had an independent security audit. First aid steps are
general guidance and are not a substitute for hands-on training or a
dispatcher. House recovery records owner steps and photos; it does not inspect
or certify work. The round-nine tools record owner observations and photos;
`shelter` and `roof` do not inspect or certify a site, `shade` positions are
approximate, `graywater` does not know your local rules, `meds` sends no
reminders or orders, `commons` does not inspect food, `water-witch` makes no
dowsing claim or water guarantee, `explorer` is not a babysitter or location
tracker, and `town-run` uses a heuristic over owner-entered grid points with no
maps, traffic or road data. The round-ten tools add these limits: `mesh-internet`
has no internet gateway or radio driver and cannot verify peers or filter every
message; `garden` uses owner-entered maturity days and is not a tested recipe;
`swarm` controls no drone, robot or live tracking and does not guarantee a
rescue; `overwatch` is not a medical alert device, fall detector or GPS tracker,
sends no messages, and has no drone control in this MVP; and `wifi-sensing` has
no radio or CSI access, never detects people, gives no medical or fall claims,
and reports false-alarm rates from owner feedback only. The round-eleven
priority-five tools add these limits: `ice-load` is an estimate from owner
readings and not structural advice; `laundry` does not inspect machines or
laundry; `road-report` shares over the paired convoy mesh with encrypted
envelopes, uses a local radio file for a simulated link or bridge and has no
GPS or live traffic; `heritage` stores text only
and shows hidden records as inactive markers; `battery-watch` has no sensor or
charger control and no fire alarm; `tank-coach` does not test water or control
equipment and refuses unsafe cases; `neighbor-skills` has no GPS, identity
verification or tracking and shows revoked records as inactive markers;
`migration` has no weather, map or traffic feed; `scrap-metal` gives possible
matches and safety coaching, not cutting instructions; and `night-power`
controls no hardware and changes no notification or alarm setting. The drone
repeater deployment simulator is a what-if calculation only: it owns, flies
and controls no drone, releases no payload, uses no radio or GPS receiver, and
its fixed wind, battery, failsafe and fallback navigation limits are
simulation defaults, not aircraft maker limits or flight approval. New
sources were checked on NWS and CDC pages.

## Round-three community layer

Ten local-first, offline community tools keep the same guardrails: no account,
API key, cloud call, telemetry, upload, price, checkout, publishing, hardware
control or deletion. Consent is explicit and revocable, safety guidance keeps
hazard, recognition, safe procedure and stop line, and the tools reuse the
existing verified sources in `offgrid/field_sources.py` with no new source
claims. They never sell commons resources.

```console
offgrid mesh-map [node-add|node-list|node-revoke|node-reconsent|location-set|location-revoke|receive|map|status|safety|sources]
offgrid skill-swap [neighbor-add|neighbor-list|neighbor-revoke|neighbor-reconsent|match|board|swap-add|swap-list|status|safety|sources]
offgrid pack-reviews [key-create|review-add|review-list|review-show|bundle-export|bundle-import|status|safety|sources]
offgrid class-in-a-box [courses|build|verify|status|safety|sources]
offgrid certification-path [path-add|milestone-add|enroll|learner-revoke|learner-reconsent|verify|verify-revoke|show|status|safety|sources]
offgrid apprentice-mode [tasks|start|show|step-done|stop|complete|session-revoke|sessions|status|safety|sources]
offgrid blackout-mode [load-add|load-list|load-disable|activate|deactivate|plan|status|safety|sources]
offgrid water-budget [tank-add|tank-list|level-set|tank-disable|use-add|use-list|window-set|estimate|status|safety|sources]
offgrid doctoring [request|receive|outgoing|incoming|approve|diagnose|advise|revoke|show|flush|status|safety|sources]
offgrid emergency-card [profile-set|profile-revoke|profile-reconsent|contact-add|contact-list|contact-revoke|contact-reconsent|show|export|cards|card|status|safety|sources]
```

- `mesh-map` lists who and what is reachable on the local mesh. A node needs
explicit consent with the consenting person named. Reachability comes from
existing `offgrid telepathy` last-heard times on the paired convoy radio: it
is not live location, shows stale and unknown plainly, and matches by label
only. Rigs heard on the mesh that are not on the consented node list are not
shown. Coordinates need a separate `--location-consent` opt-in; revoking node
consent hides the node and turns location off until a fresh opt-in. Revoked
records are hidden, not deleted and not trimmed at the cap.
- `skill-swap` is an opt-in local board of skills offered and needed, with
exact case-insensitive matches and a recorded swap ledger. There are no
prices, payments, money or commons-resource sales, and the tool verifies no
identity, license or skill. Revoking consent hides the neighbor and related
swaps in views while keeping the stored history; consent can be renewed.
- `pack-reviews` signs 1-to-5 star local field-pack reviews with a local
Ed25519 key stored owner-only (or creates one on first review) and signs a
canonical review domain. Reviews export as offline JSON bundles and import
with signature checks. A valid signature proves only that a key-holder signed
the text: `identity_verified` stays false and there is no central authority,
rating service or safety audit. Tampered reviews fail verification; existing
export files are not overwritten.
- `class-in-a-box` builds a new folder for one Learning Center domain or topic
with `index.html`, `README.txt`, JSON and plain-text lessons, and a
`class-in-a-box.json` manifest with SHA-256 hashes. `verify` checks sizes,
hashes, offline flags and rejects extra files or links. The package contains
no programs, scripts, zip archives or network calls, does not detect or write
to USB hardware, and refuses a non-empty output folder without deleting
anything. Lessons reuse the offline Learning Center and keep safety text.
Saved personal learning profile fields (goals, project, region, emergency
number and units) are not copied into the package; custom topics the owner
chose are included. The package is not a certificate.
- `certification-path` stores local paths with ordered milestones and plain
criteria. A learner needs explicit consent; a different local verifier must
confirm evidence for each milestone in order. Revoking a verification keeps
the record with a revoked marker and also revokes later milestones for that
learner until they are verified again. Learner consent can be revoked and
renewed; revoked learners and their verifications are hidden, not deleted.
There is no central authority, license or recognized certificate.
- `apprentice-mode` saves consent-based guided sessions from the existing
`field_mode` checklists. A session snapshots the steps and stop lines, records
steps only in order, and completes only when every step is done, the session
was not stopped and the mentor confirms. `stop` closes a session with a
reason. `session-revoke` withdraws apprentice and mentor names, hides the
labels and the consenting-person label, marks consent withdrawn and stops an
active session; the record is kept. It is a checklist helper, not a course or
proof of competence.
- `blackout-mode` saves a one-command low-power posture plan from owner-entered
loads and watts. Medical, communication and critical loads always stay in the
plan; comfort and deferrable loads are shed by priority while they fit the
budget, with a plain warning when always-keep loads exceed it. It recommends a
manual screen and light dim target and a manual action list, but it does not
switch, dim or turn off any hardware, change `offgrid quiet` notification
quiet hours or silence any smoke, carbon monoxide or medical alarm.
- `water-budget` tracks owner-entered tank capacity, level, reserve and daily
use. Usable water is each tank's level above reserve; average daily use over
the window (default 7 days, set 1 to 90) divides window use by calendar days
from the first logged day in the window (or window start) through today, so
zero-use days after the first entry count. With no logged use in the window
it makes no days-remaining claim. It estimates days remaining and a rough
run-out date with low-water warnings. It has no tank, leak or quality sensor
and makes no water-quality claim.
- `doctoring` lets one paired OffGrid rig ask a neighbor on the same convoy
radio for help with the OffGrid hub. A requester needs explicit consent and
chooses read-only summary checks. The helper receives the request and must
approve that one request with `--consent`. The requester then runs `diagnose`,
which runs built-in read-only summary checks on the requester's own hub (app
version, storage, field JSON counts, action log summary and radio pairing
status) and sends only that summary to the helper. The helper reads it after
`receive` and may send plain text advice with `advise`. Nothing is shared
before approval, and the helper gets no remote access. Summaries send no file
contents, keys, passwords or contacts, and OffGrid accepts no remote
commands, shell commands, edits, resets, installs or auto-fixes. Doctoring
uses the existing convoy pairing and radio file with a separate `doc-`
envelope prefix, derived key and MAC domain, so Telepathy ignores it. Either
side can revoke; local revocation is saved even when the rig is unpaired, the
radio is unavailable or the outbox is full, and cancels any queued request,
approval, summary or advice message for that request. Revoked request records,
summaries and advice are hidden, not deleted. Radio delivery is not
guaranteed. It is hub help only, not medical advice.
- `emergency-card` adds household emergency info and consented contacts and
reuses the existing `field_mode` emergency cards directly for first aid,
water, fire and power guidance; it does not copy that guidance. The owner
profile can be hidden and shown again with consent, and contact consent can
be revoked and renewed; revoked records are hidden, not deleted. `show` and
`card` print locally; `export --format text|html --out PATH` writes a
printable, script-free local file and refuses to overwrite an existing file.
It never uploads, prints, sends or publishes by itself, and is not a medical
record or proof of identity.

These tools keep these limits: `mesh-map` has no GPS, live tracking or
coverage promise; `skill-swap` verifies no skill or identity and has no money;
`pack-reviews` signatures do not prove key ownership or pack safety;
`class-in-a-box` builds study material only and does not touch USB hardware;
`certification-path` records local sign-offs only and is not a certificate;
`apprentice-mode` is a checklist helper, not training or certification;
`blackout-mode` controls no hardware and changes no alarm or quiet-hours
setting; `water-budget` is an arithmetic estimate only, not a sensor or water
test; `doctoring` runs read-only hub summary checks on the requester's own hub
only after helper approval, gives the helper no remote access, commands or
auto-fix, and gives no medical advice; and `emergency-card` reuses
`field_mode` cards, stores local plaintext, and is not a medical record.

## Round-thirteen field tools

Ten local-first, offline tools keep the same guardrails: no account, API key,
cloud call, telemetry, upload, price, checkout, hardware control or silent
deletion. Every tool needs explicit revocable consent where personal or
community data is involved, shows plain safety stop lines, refuses at its
history cap without trimming, refuses over-limit text instead of cutting it,
and preserves a corrupt state file (including malformed inner lists) unchanged
instead of overwriting it. State stays local and unencrypted under
`.offgrid/field/`; keep the device private.

```console
offgrid well-guardian [well-add|well-list|well-revoke|well-reconsent|check-add|check-list|test-add|test-list|ack|status|safety|sources]
offgrid kitchen-scheduler [cook-add|cook-list|cook-revoke|cook-reconsent|slot-add|slot-list|slot-cancel|slot-done|prep-add|prep-list|status|safety|sources]
offgrid lightning [observe|observe-list|plan-set|plan-list|plan-revoke|plan-reconsent|status|safety|sources]
offgrid lumber-grader [piece-add|piece-list|defect-add|defect-list|screen|status|safety|sources]
offgrid mind-check [checkin-add|checkin-list|checkin-show|checkin-revoke|checkin-reconsent|summary|status|safety|sources]
offgrid coop-brain [group-add|group-list|group-archive|group-restore|check-add|check-list|ack|production-add|production-list|status|safety|sources]
offgrid watershed [site-add|site-list|site-revoke|site-reconsent|feature-add|feature-list|map|guide|status|safety|sources]
offgrid sharpening [tool-add|tool-list|session-add|session-list|coach|status|safety|sources]
offgrid barter-reserve [plan-set|plan-revoke|plan-reconsent|item-add|item-list|skill-add|skill-list|plan|status|safety|sources]
offgrid welcome-wagon [newcomer-add|newcomer-list|newcomer-revoke|newcomer-reconsent|visit-add|visit-list|visit-done|welcome|status|safety|sources]
```

- `well-guardian` keeps consent-based well profiles, owner checks for power,
  water, sanitary and hardware items, water-test records and open/acknowledged
  alerts. It refuses to work on electrical or pump hardware and gives no
  electrical, water-treatment or repair procedure; owner text is a log, not a
  measured value. A failed water test or problem check stays open until `ack`
  with a note. Revoking well consent hides the well, checks and tests while
  keeping them for reconsent.
- `kitchen-scheduler` keeps consent-based cooks, meal slots, overlap refusal,
  prep safety checks and slot completion. `slot-done` requires the latest prep
  check for that slot to be safe; it refuses without one. The prep check is a
  self-report, not a food inspection or laboratory test. Revoking cook consent
  hides the cook and slots; hidden slots cannot be marked done, do not block
  new bookings, and show an overlap warning if consent returns beside a newer
  slot.
- `lightning` records owner-log thunder or lightning observations and applies
  a 30-minute wait from the last logged event. With no observations it never
  says all-clear, and it always keeps `official_all_clear` false: it has no
  weather feed, radar, lightning detector or official alert. A shelter plan
  needs consent, refuses addresses and coordinates, and can be revoked or
  renewed.
- `lumber-grader` records salvaged piece dimensions, context and owner-found
  defects, then screens for nonstructural or workshop use only. It never
  issues a grade stamp and always keeps `structural_use_approved` false; any
  structural use requires a qualified grader. Paint, rot, mold, fire or char
  and similar stop defects make screening reject the piece and show a stop
  line.
- `mind-check` is a private self check-in log, not a diagnosis, risk score,
  therapy or crisis service. Each check-in needs consent; `danger-now yes`
  shows urgent crisis steps. It always shows 988 and 911 crisis resources and
  never contacts anyone. Revoking consent hides the entry for list, show and
  summary;   action log entries omit scores and notes, and hidden markers omit the
  check-in time. It is not a medical record.
- `coop-brain` keeps small chicken and goat groups, health or housing checks
  with signs, alerts, production records and archive/restore. Health watch or
  problem checks show a veterinarian stop line. It gives no diagnosis,
  medication, dose or treatment and is not a veterinarian. Production records
  are owner-entered counts only.
- `watershed` keeps consent-based local site labels and owner observations of
  streams, wells, ponds, springs, low spots and similar features. It stores no
  GPS, coordinates, addresses, map link or water-test result, and makes no map
  lookup, survey or flow measurement. `guide` lists local observation steps and
  official lookup targets without using the network; `map` prints a simple
  text order, not a scale drawing. Revoking site consent hides the site and
  its features.
- `sharpening` logs tools and hand-sharpening sessions, and gives hand-tool
  coaching for knives, axes, pruners, hoes, mower blades, chains and other
  tools. Grinder, bench grinder and mower-blade coaching is only a stop card
  with no powered steps; a grinder session is refused unless guard, eye
  protection and wheel inspection are all confirmed. It gives no powered
  sharpening instruction and changes no machine.
- `barter-reserve` keeps a private reserve plan with an owner-chosen cash
  coverage band, barter item quantities and trade skills. It gives no
  financial, legal or tax advice and stores no prices or exact cash amounts.
  Common currency amounts (including written-out amounts), currency units,
  addresses, coordinates and hiding-place phrases are refused before saving. A
  bare five-digit number is treated as a possible ZIP code, while a five-digit
  quantity with a common unit is allowed. A note that is only a number is also
  refused; other numbers without a currency label are not treated as money.
  The screen cannot catch every possible amount or location, so keep private
  details out of notes. Revoking plan consent hides the plan, items and skills
  while keeping them.
- `welcome-wagon` keeps consent-based newcomer records, welcome, follow-up or
  check-in visits, outcomes and a plain welcome checklist. It refuses
  addresses, ZIP codes, coordinates and location hints. It runs no background
  check, vets no one, and sends no message, publication or money; "declined"
  tells the visitor to respect the no. Revoking newcomer consent hides the
  newcomer and visits while keeping the stored history.

Each Round-thirteen tool has a local action log, an explicit `safety` action
with hazard, why, recognition, safe procedure, stop-and-get-help and official
sources, and a `sources` action. New verified official sources live in
`offgrid/field_sources.py` (`ROUND13_SOURCES`) from CDC, EPA, USDA FSIS, U.S.
Forest Service Forest Products Laboratory, NWS, SAMHSA, 988 Suicide & Crisis
Lifeline, APHIS, USGS, OSHA, Ready.gov and the FTC. Tests in
`tests/test_field_round13.py` cover registration, help and docs action lists,
no-network imports, official sources, safety blocks, corrupt and wrong-version
state preservation, cap refusal, consent and revocation, privacy refusals and
domain behavior. These tools have no hardware sensor, network, account, map,
payment or emergency-service connection, and no tool replaces a qualified
electrician, well contractor, food-safety professional, qualified lumber
grader, clinician or crisis line, veterinarian, hydrologist, qualified
sharpening mechanic, financial adviser or emergency service.

## Drone repeater deployment simulation round

One local, simulation-only tool plans and tests a drone carrying, releasing and
retrieving a Meshtastic or MeshCore repeater node at a treetop or mast position.
It has no account, API key, cloud call, telemetry, upload, price, checkout,
hardware control, radio, GPS receiver or network use. It owns no drone, flies
no drone, releases no payload and never has been tested with a real aircraft,
Meshtastic or MeshCore radio. All flight, wind, battery, link, failsafe and
fallback navigation results are simple arithmetic from fixed simulation
defaults, not aircraft maker limits, weather data or flight approval. The
simulation enforces a geofence around launch, keeps the site inside it, records
an explicit return-to-home or land-in-place decision for each failsafe, and
writes a retrieval marker when the simulated drone lands away from launch. No
simulated flight launches or moves without a recorded human launch
confirmation; there is no autonomous flight, pursuit, following or tracking.
The `part-107` action gives a plain Part 107 guidance flow, not legal advice or
flight authorization. State is local and unencrypted under `.offgrid/field/`;
keep the device private.

```console
offgrid drone-repeater [plan-set|site-survey|plan-list|weather|drop-zone|launch-confirm|simulate|checkin|retrieve|markers|marker-resolve|limits|range|runs|status|privacy|archive|part-107|safety|sources]
```

- `plan-set` saves one active plan for a site label: tree or mast, mount height,
distance from launch, geofence radius around launch (default distance plus 100
m; it must be at least 25 m beyond the site, so the site stays inside the
fence), Meshtastic or MeshCore node, cruise and release altitude, speeds,
sustained wind and gust limits, battery reserve and low-battery threshold,
failsafe action (`return` or `land`), link-loss timeout, hover time, known
landmarks, mesh relays and the non-GPS fallback order. Site labels and
notes refuse addresses, ZIP codes, coordinates, email addresses, phone numbers
and web links. A plan without at least one non-GPS fallback is refused: GPS
must not be the only navigation. `gps` cannot be listed as a fallback. Release
altitude must be at least 2 m above the mount and not above cruise altitude;
gust limit must be above the sustained wind limit; the low-battery threshold
must be above the reserve. A new plan clears any ready launch confirmation, so
a person must confirm again. Old plans are kept as hidden markers for
`plan-list --all`; the plan history caps at 200 and refuses instead of trimming.
- `site-survey SITE_LABEL --structure-health good|fair|poor|unknown --access
TEXT --owner-permission yes|no|unknown --hazards TEXT [--photo FILE]...`
records tree or mast health, access, owner permission and nearby hazards before
`plan-set`, copies each JPG, PNG, GIF or WebP photo into private local state,
records its SHA-256 and does not analyze images. `plan-set` warns when the site
has no survey.
- `weather --wind-mps W [--gust-mps G] [--air-temp-c C] [--note TEXT]` records
owner-measured weather and wind data. `simulate` and `retrieve` use the saved
weather when `--wind-mps` is omitted. New weather or wind data makes an earlier
launch confirmation stale. Below 10 C, the simulation applies a labelled
conservative cold-weather battery penalty and warning, not maker data.
- `drop-zone --canopy-height-m H --clear-radius-m R --people-below yes|no
--animals-below yes|no --power-lines yes|no --roads yes|no --water yes|no
--landowner-permission yes|no` records the drop zone and ground clearance for
the active plan. A simulated deploy release warns when no record exists and is
refused when the latest record is not clear.
- `launch-confirm --for deploy|retrieve` records a human confirmation for one
simulated flight attempt. It refuses without all seven named preflight checks:
`--check-plan-limits yes`, `--check-wind-gust yes`, `--check-airspace yes`,
`--check-people-drop-zone yes`, `--check-payload-mount yes`,
`--check-battery yes` and `--check-failsafe yes`. The single `--confirmed yes`
shorthand is not accepted for launch confirmation. Confirmations expire after
15 minutes and become stale when new weather or wind data is recorded; stale
confirmations are refused clearly and must be recorded again. For `deploy`,
the confirmation is bound to the active plan. For `retrieve`, it is bound to
the deployment run's plan snapshot: pass `--run DEPLOY_RUN_ID` to choose the
target, or omit it to use the latest pending deployed node. It refuses a
confirmation for a different plan snapshot, target run or weather record.
`simulate` and `retrieve` refuse without a fresh matching confirmation; each
attempt consumes it, including a no-go attempt, a failsafe or a refused
full-marker attempt, and the run stores the confirmation and its checked items.
No simulated flight can launch or move on its own, and the tool never pursues,
follows or tracks anyone.
- `simulate` runs a deployment after the human launch gate: takeoff, outbound
cruise, descent to the site, station-keeping hover, release, return and landing.
`--wind-mps` and `--gust-mps` set the weather, or the saved measured weather is
used. `--wind-direction steady|headwind|tailwind|crosswind` sets one wind
relative to the outbound flight path, and `--outbound-wind-mps` or
`--return-wind-mps` set each leg separately; return energy and failsafe return
use the return-leg headwind. `plan-set` also accepts owner-set
`--wind-uncertainty-mps`, `--hover-uncertainty-s` and
`--battery-uncertainty-pct`; each run reports best, expected and worst mission
and return energy and refuses takeoff (`no_go_worst_case`) when the worst-case
return lands below the reserve. `--air-temp-c` applies the labelled cold
battery penalty. The simulation refuses to take off when wind or gust is above
the plan limits (`no_go_wind`), or when battery is at or below the low-battery
failsafe threshold or cannot finish the estimated mission above that threshold
(`no_go_battery`). Each run records battery start and end, duration, events,
the navigation mode per leg, energy range, cold-weather penalty, checked
preflight items, warnings, `simulated: true`, `real_drone_flown: false` and
`real_radio_used: false`. Runs cap at 500 and refuse instead of trimming.
- `--fault` and `--fault-phase` inject one fault at the start of `outbound`
(after takeoff), `site` (after arrival, before release or pickup) or `return`
(at the site after release or pickup). `link-loss` waits the plan timeout,
then applies the failsafe. `low-battery` applies the low-battery failsafe at
the threshold. `gust` triggers the same failsafe. `geofence` simulates drift or
a command that would carry the simulated drone past the geofence boundary: the
geofence holds it inside the fence and starts the failsafe, and the simulated
drone never crosses the boundary. Every failsafe records a plain decision in
`failsafe_decision`: `return_to_home` when the plan failsafe is `return` and
the return lands at or above the reserve, otherwise `land_in_place` with the
reason, position, battery, reserve and return-energy values. With
`--failsafe land`, failsafes land in place even when a return would fit. A
fault before release leaves `released: false` and `node_status: not_deployed`;
after release the node stays `deployed` in the field. Runs record `landed_at`,
`drone_home`, `geofence_m`, `within_geofence`, `geofence_excursion_attempted`,
`geofence_enforced` and plain warnings when the simulated drone lands away
from launch. `plan-set` refuses a geofence that does not keep the site inside
it; an older saved plan snapshot without a geofence uses the same default.
- When the simulated drone lands away from launch, the run writes one retrieval
marker for the simulated drone (`kind: drone`) or the drone and its attached
node (`kind: drone_and_node`) with the run id, deployment run id, site label,
radio, landing position and node status. The marker is stored locally, added to
the run (`marker_id`, a `retrieval_marker` event and a warning), and counted in
`status` as `open_marker_count`. `markers` lists open markers (or `--all` for
resolved rows too). `marker-resolve --marker MARKER_ID --confirmed yes` marks a
marker `resolved` only after a person confirms the recovery; it never moves or
recovers anything. Markers cap at 500 and refuse without saving a run or
trimming; such a refused attempt still consumes the human launch confirmation.
- `gps-loss` shows the fallback design. With GPS lost, the simulation picks the
first usable fallback in plan order. `optical-flow` works only at or below
15 m altitude and 6 m/s wind; `landmark` needs at least one known landmark;
`mesh` needs at least one mesh relay and a site within 1000 m. If no fallback
works at that phase, the simulation holds briefly and auto-lands at the current
position. `nav_log` records `gps` normally or the fallback mode per leg, and
`none` when no fallback is usable. `plan-set` warns when the chosen fallbacks
cannot cover the cruise altitude or distance.
- `checkin` records a simulated check-in over the Meshtastic or MeshCore mesh
for the latest deployed node (or `--run RUN_ID`): `--heard yes` marks
`checked_in`; `--heard no` marks `checkin_missed` and says a miss does not
prove the node failed. `--hops` is 1 to 8. A multi-hop check-in with too few
planned mesh relays adds an unverified warning. No real radio is used.
- `retrieve` simulates a second flight to pick up the node and return it. It
needs a released deployed node; a node with no recorded check-in still can be
retrieved, with a warning. `node_returned` is true only when the simulated
drone brings the node back to launch: a failsafe return after pickup counts,
while an auto-land after pickup away from launch marks the deployment run
`with_landed_drone`, removes it from pending nodes and refuses later check-in
or retrieval of that node. The deployment run's `node_status` becomes
`retrieved` only when the node comes back to launch.
- `part-107` is a local guidance wizard, not legal advice, flight approval or
FAA authorization. It takes `--purpose business|recreational|unsure`,
`--weight-g` (all-up weight including the node, mount and release hardware),
`--altitude-ft`, `--controlled-airspace`, `--visual-line-of-sight`,
`--over-people`, `--night`, `--payload-drop`, `--pilot-certificate`,
`--registered` and `--trust-test` (`yes`, `no` or `unknown` for the answer
flags). It reports whether Part 107 applies, whether a remote pilot
certificate, registration, TRUST, Remote ID, airspace authorization or waivers
are needed, and lists requirements, warnings, blockers, missing or unconfirmed
answers and an eight-step flow. Work or business use needs Part 107 even when
the drone weighs under 250 g: a sub-250 g drone does not avoid Part 107 for
business, and every drone flown under Part 107 must be registered and marked.
The 250 g registration exception applies only to a drone under 250 g flown
under the Exception for Limited Recreational Operations. Unsure is treated as
Part 107. The guidance flags the 55 lb small UAS limit, the Part 107 400 ft,
100 mph, 3 statute mile visibility and cloud-clearance limits, controlled
airspace authorization, operations over people, night anti-collision lighting,
the 14 CFR 107.23(b) rule against dropping an object in a manner that creates
an undue hazard, the hazardous-material limit and the external-load weight and
security rules. It never writes state or claims a flight is approved.
- `limits` is a read-only no-go check for the saved plan: it shows the highest
wind, lowest battery and longest hover that still allow a safe return under the
simulation rules. It writes no run, needs no confirmation and does not change
state. `range` gives a rough mesh range estimate from mount height, antenna
height, node power, radio preset and terrain penalty; it is labelled a rough
estimate, not a coverage promise. `runs`, `markers` and `status` summaries
redact site labels.
- `privacy` reviews the unencrypted local state file, warns when it is readable
by other local accounts, counts old runs and shows redacted run summaries.
`archive --older-than-days N --mode archive|clear --confirmed yes` archives old
runs to private `drone-repeater-archive.json` with redacted site labels or
clears them after explicit confirmation. `offgrid field-alerts` also shows open
drone retrieval markers, simulated drones that landed away from launch and
overdue or missed check-ins with last-heard age and stale flag (a last-heard time older than 24 hours is stale and overdue).
- `runs` lists recent simulation runs, newest first, up to `--limit`. `status`
shows the active plan, pending simulated nodes, the count of nodes with a
simulated drone that landed away from launch, open retrieval markers and ready
launch confirmations, last-heard age and stale flags, and honest flags: `simulation_only: true`,
`real_drone_flown: false`, `drone_owned: false`, `hardware_control: false`,
`network_used: false`, `real_radio_used: false`, `gps_required: false`,
`gps_only_navigation_allowed: false`, `human_launch_confirmation_required: true`,
`autonomous_flight: false` and `autonomous_pursuit: false`.
- `safety` gives a plain block with hazard, why, recognition, safe procedure,
stop-and-get-help and official sources. `sources` lists verified records from
`offgrid/field_sources.py`: the reused FAA drone and recreational flyer rules,
NWS wind safety and FCC RF safety, plus three new official records for this
round (FAA Part 107 regulations, FAA drone registration and 14 CFR 107.23 from
eCFR). The tool does not replace a tested aircraft preflight checklist, the
aircraft maker's limits, FAA rules, local radio rules or emergency services.

The Field checklists and printable packets include `drone_repeater_flight`
with launch, release, check-in and retrieval steps, stop lines and a Part 107
quick list. Each action writes to the local action log without site labels,
plan notes or check-in notes. Tests in `tests/test_field_drone_repeater.py` cover
registration, help and docs action lists, no-network imports, official
sources, the safety block, corrupt, wrong-version and malformed state
preservation, plan validation, GPS-only refusal, nominal deploy, check-in and
retrieval, wind and battery no-go limits, link-loss, low-battery and gust
failsafes with auto-return and auto-land, optical-flow, landmark and mesh
fallbacks with GPS loss, retrieval faults, caps and action-log privacy. New
round tests cover human launch confirmation refusal, single-use confirmations,
plan-change invalidation, geofence plan validation and the geofence fault with
return or land, explicit return-to-home and land-in-place decisions, retrieval
markers and their resolution and cap, strict marker and gate state with legacy
state loading, and Part 107 guidance for business under 250 g, recreational
weight thresholds, waivers, controlled airspace, night, payload drop, heavy
weight, input validation and sources.

## Round-eight household and community field tools

Ten local-first, offline household and community tools keep the same guardrails:
no account, API key, telemetry, cloud call, upload, price, checkout, hardware
control or silent deletion. Each tool needs explicit consent for its first
record, shows a clear privacy note, can hide records by revoking consent while
keeping them, and requires a new explicit consent to show them again. Each has
a local action log, an explicit `safety` action with hazard, why, recognition,
safe procedure, stop-and-get-help and official sources, and a `sources` action.
New verified official sources live in `offgrid/field_sources.py`
(`ROUND8_LOCAL_SOURCES`) from EPA, CDC, Ready.gov, AirNow, CPSC, FMCSA, NCCIH,
FTC and Poison Help. Tests in `tests/test_field_round8_tools.py` cover
registration, help and docs action lists, no-network imports, official sources,
safety blocks, corrupt, wrong-version and malformed state preservation, cap
refusal, strict text refusal, consent and revocation, contact privacy refusals,
printable HTML escaping and domain behavior. The shared contact screen refuses
phone numbers in phone format: US-style 3-3-4 groups such as `555-123-4567`,
a bracketed area code, 2-2-4-4 international groups, or a leading
country-code plus. A bare run of 10 digits is not a phone number, so a
quantity or lot code like `1234567890 gallons` is allowed. None of these tools replaces a
qualified electrician, utility, clinician, poison center, veterinarian,
fire department, emergency service, cargo-securement professional or legal
adviser.

```console
offgrid compost-brain [pile-add|pile-list|obs-add|obs-list|coach|guide|revoke|reconsent|status|safety|sources]
offgrid rain-barrels [barrel-add|barrel-list|reading-add|reading-list|network|guide|revoke|reconsent|status|safety|sources]
offgrid fence-line [line-add|line-list|inspection-add|inspection-list|guide|revoke|reconsent|status|safety|sources]
offgrid herb-garden [bed-add|bed-list|plant-add|plant-list|plan|guide|revoke|reconsent|status|safety|sources]
offgrid load-secure [load-add|load-list|guide|revoke|reconsent|status|safety|sources]
offgrid bulletin [bulletin-add|bulletin-list|bulletin-withdraw|export|revoke|reconsent|status|safety|sources]
offgrid battery-commons [battery-add|battery-list|loan-add|loan-return|loan-list|guide|revoke|reconsent|status|safety|sources]
offgrid smoke-guardian [plan-set|plan-list|observation-add|observation-list|advice|revoke|reconsent|status|safety|sources]
offgrid skill-tree [node-add|node-status|link-add|node-list|link-list|tree|next|revoke|reconsent|status|safety|sources]
offgrid pen-pal [pal-add|pal-list|letter-add|letter-list|letter-show|export|guide|revoke|reconsent|status|safety|sources]
```

- `compost-brain` keeps a local pile list, owner observations and simple
  coaching rules of thumb with no sensor, lab test, guaranteed recipe or safe-use
  guarantee. It refuses to coach meat, bones, grease, dairy, pet waste,
  diseased plants, seeded weeds, charcoal or coal ash and treated or pressed
  wood. Piles cap at 60 and observations at 1000; records refuse instead of
  trimming. Revoking consent hides piles and observations while keeping them.
- `rain-barrels` keeps consent-based barrels and owner readings, estimates
  available water from the last level and capacity, and warns about missing
  screens, mosquitoes and overflow. Rain barrel water is never marked potable;
  it gives no drinking-water approval, pump or valve control. Barrels cap at
  100 and readings at 2000. Revoking consent hides barrels and readings while
  keeping them.
- `fence-line` keeps local fence lines and owner inspections with downed-wire,
  wildlife, electric-energizer and lightning stop lines. It refuses addresses,
  coordinates, email, phone numbers and web links. Lines cap at 100 and
  inspections at 2000; the latest inspection sets the line status, and a
  problem or downed-wire report becomes a stop line. Revoking consent hides
  lines and inspections while keeping them.
- `herb-garden` keeps consent-based beds, plants and a simple garden plan. It
  gives no medical advice, diagnosis, cure claim, dosage, preparation recipe or
  treatment instruction, and refuses dosage or medical-claim wording. Beds cap
  at 100 and plants at 1000. Revoking consent hides beds and plants while
  keeping them.
- `load-secure` checks owner-entered load weight, tiedown count, working load
  limit, edge protection and tiedown damage, then shows plain warnings. It
  never certifies legal compliance or gives engineering approval. Loads cap at
  500. Revoking consent hides loads while keeping them.
- `bulletin` keeps consent-based community notices, lets the owner withdraw a
  notice, and prints local plain-text or escaped HTML copies with a print
  stylesheet. It refuses addresses, ZIP codes, coordinates, phone numbers,
  email addresses and web links, does not publish or send, and refuses to
  overwrite an existing export file. Bulletins cap at 200. Withdrawn notices
  and notices hidden by revoked consent are kept as hidden markers and omitted
  from new exports; revoking consent blocks export.
- `battery-commons` keeps shared power tool battery records and loans.
  Damaged, swollen, hot, wet or modified batteries show stop lines and cannot be
  loaned. It does not charge, test, repair or control batteries or chargers and
  does not replace a smoke alarm. Batteries cap at 200 and loans at 2000.
  Revoking consent hides batteries and loans while keeping them.
- `smoke-guardian` keeps a consent-based household smoke plan and owner-entered
  AQI and symptom notes, then gives local advice steps. It has no live air
  quality, weather, wildfire, smoke-sensor or evacuation feed, no location
  lookup and no medical diagnosis; AQI bands are based only on the owner's
  entries. Plans cap at 100 and observations at 2000. Revoking consent hides
  the plan and observations while keeping them.
- `skill-tree` keeps consent-based skill nodes, statuses and prerequisite
  links, prints a simple text tree, lists unlocked and blocked skills, and
  refuses prerequisite cycles. It is a learning map only, not training, a
  certificate, a license or a safety approval. Nodes cap at 300 and links at
  1000. Revoking consent hides nodes and links while keeping them.
- `pen-pal` keeps consent-based pen pals and letters, shows letter bodies only
  on demand, and prints local plain-text or escaped HTML copies with a print
  stylesheet. It refuses addresses, ZIP codes, coordinates, phone numbers,
  email addresses and web links; it does not match people, verify identity or
  age, send, mail, publish or receive letters, and refuses to overwrite an
  existing export file. Pals cap at 100 and letters at 2000. Revoking consent
  hides pals and letters, keeps them and blocks export.
