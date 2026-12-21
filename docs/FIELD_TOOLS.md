# Field tools: update, health, digest, guardian, power, voice, convoy, parts, repair, and round-five tools

The first nine tools are the round-two field set. The scavenging upgrades in
sections 8 and 9 add safety and recycling depth. Sections 10 to 19 add the ten
round-five field tools: translator, tool ledger, weather, greenhouse, medical
vault, livestock guard, seed ledger, workshop spotter, camp planner and story
keeper.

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
  tests.test_field_story tests.test_field_round5_cli
```

All sensor, valve, generator, convoy, voice, weather, greenhouse, livestock,
camp and speech behavior in these tests uses simulators and injected
callbacks. No real hardware has been tested. None of these tools replaces a
fuse, breaker, thermostat, smoke alarm, carbon-monoxide alarm, veterinarian,
qualified technician, or local emergency services. The medical vault has not
had an independent security audit.
