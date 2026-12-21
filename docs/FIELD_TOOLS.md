# Field tools: update, health, digest, guardian, power, voice, convoy, parts, repair

These nine tools help a person run an off-grid rig without a cloud account.
Everything stays on this machine. There is no sign-in, no API key, no telemetry,
no price and no checkout. Each tool keeps its state under `.offgrid/field/` in
the workspace (except the update tool, which uses the field pack's own
folder), and each tool writes its automatic actions, alerts and decisions to
`.offgrid/field/actions.json` so the digest can show them.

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

## Tests and limits

The focused tests run with:

```console
python3 -m unittest tests.test_field_health tests.test_field_digest \
  tests.test_field_guardian tests.test_field_safe_update tests.test_field_power \
  tests.test_field_voice tests.test_field_convoy tests.test_field_parts \
  tests.test_field_repair tests.test_field_cli tests.test_field_recycling
```

All sensor, valve, generator, convoy and voice behavior in these tests uses
simulators and injected callbacks. No real hardware has been tested. None of
these tools replaces a fuse, breaker, thermostat, smoke alarm, carbon-monoxide
alarm or a qualified technician.
