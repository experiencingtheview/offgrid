# OffGrid mission and staged roadmap

OffGrid starts small and grows with its community. One person with a laptop in
one room should get value today. A homestead, motorhome, business, farm,
village or convoy should be able to grow from the same local core without a
central account or a required cloud service.

The project is free and open source under the MIT licence so people can audit
it, repair it and carry it offline.

## Rules that do not change as it grows

- **Local first, network opt-in.** No telemetry, no hidden upload. Sync, the
  friend mesh, online research and downloads only run when you start them or
  schedule them.
- **Honest help.** Do the task the person asked for, then give the honest
  take. Bad news comes first and plainly. A joke or a comfort line never
  replaces a fact, hides a failure or invents good news.
- **Nothing is trusted on its own.** New lessons are scanned offline. Clean
  notes wait as pending; questionable or conflicting ones go to quarantine
  with cited sources where available. Accepted notes are the only notes that
  leave the system. Secret-like notes are not stored.
- **No remote physical control.** A friend or a remote hub cannot trigger your
  shell, camera, drone, greenhouse or agent. Permission stays local.
- **A feature is "ready" only when it has code, tests, limits and instructions.**
  Until then it is "planned" and the interface says so plainly.
- **Evidence stays local and cycles.** Incidents and saved clips live in one
  local ledger under `.offgrid/evidence`. Unpinned clips cycle oldest-first
  under the stored size and age limits. Pinning an incident keeps its clips
  until you clear the mark, and incident timestamps and metadata survive
  cycling. Sharing outside the system is refused by default and needs both an
  explicit system opt-in and an explicit per-incident request, which is
  recorded on the incident.
- **Physical tools are not weapons.** Cameras, lights and drone deterrence are
  for awareness and safety, must follow local law, and must never treat an
  imperfect recognition result as proof that a person is a threat.

## Place profiles

`offgrid home setup` stores a private plan in `.offgrid/home.json`. It records
the kind of place, wanted future modules, and privacy limits. No profile turns
on hardware that is not built.

| Profile | Best for | Focus |
|---|---|---|
| `room` | room, apartment, small home | chat, memory, offline library, phone alerts and dictation |
| `motorhome` | motorhome, van, vehicle | camera motion and drones later, local road survey, phone pairing |
| `property` | small property or homestead | security, greenhouse, shared learning |
| `business` | shop, workshop, business | local security checks, clear team alerts |
| `farm` | large farm or ranch | greenhouses, equipment, wider local mesh |
| `village` | village or neighborhood | linked hubs, shared alerts, opt-in shared learning |
| `convoy` | nomads and vehicles in a group | local road survey, mesh alerts, phone pairing |

`offgrid home` shows the plain dashboard. `offgrid home menu` opens a numbered
menu for people who do not want to remember commands. Setup also applies the
plan's footage cycle and keep limits to the local evidence ledger: an existing
ledger gets those limits, and a new ledger uses them when it is first created.
Without a saved plan, a new ledger uses config (`evidence_max_mb`, default
128 MB; `evidence_max_age_days`, default 14 days). Stored ledger limits then
win over config/env until you change them with `offgrid home limits` or run
setup again. `offgrid home status` and `offgrid home status --json` show the
real ledger counts, limits, disk used and oldest kept clip.

## Capability map

### Code and conversation

- **Ready:** multi-agent planning, coding, review, tests, honest reports and an
  interactive chat (`offgrid run`, `offgrid chat`).
- **Ready:** companion style in chat. It adds warmth and dry wit while keeping
  the honesty rules last. `offgrid chat --no-companion` turns it off.
- **Ready now - opt-in local wake-word voice call software:** `offgrid
  voice [status|call|log]` and `offgrid/voice_call.py`. A local hub enables
  voice with `offgrid voice call --enable-voice`, `voice_call: true` in
  config, or `OFFGRID_VOICE_CALL=1`; `--wake-word` / `wake_word` /
  `OFFGRID_WAKE_WORD` sets the phrase (default `hey offgrid`). The session
  detects the wake word, opens a hands-free call, accepts dictated tasks or the
  local `help` command, speaks replies through the audio backend, and records
  each exchange and result in a private local log (`.offgrid/voice/calls.jsonl`,
  mode 0600). Dictated tasks go through the normal OffGrid team and command
  policy. The deterministic simulated audio backend uses scripted utterances
  with no microphone or network, so the full flow runs in CI and demos.
- **Hardware-dependent gap:** real microphone capture needs microphone
  hardware, a local speech-to-text engine and validation on real hardware. The
  local microphone backend is not enabled or validated in this build and
  raises a clear error instead of pretending. `--speak` still reads replies
  aloud through an offline system voice.

### Information people carry

- **Ready:** searchable offline library with file and line citations, plus
  lesson scanning and source research with a `why` line.
- **Ready:** six short project-authored starter guides bundled under MIT
  (`offgrid library guides`, `offgrid library guides --install`): mechanical
  and electrical diagnostics and repair, safe scavenging and reuse,
  agriculture, construction and landscaping, sciences, and honest
  comfort/humor. They are starter checklists with clear cautions, not full
  external packs, and say so in the library listing.
- **Ready to download:** water, field medicine, disaster survival, Appropedia
  (building, water, sanitation, energy, food), coding references and a medical
  encyclopaedia.
- **Planned:** full openly licensed external packs for mechanical and
  electrical diagnostics and repair, agriculture, construction, landscaping,
  sciences and humor/comfort. Each pack needs a known source, licence and test
  before it is offered.
- **Ready habit:** repair advice should first look for safe reuse of on-hand
  materials and spare parts, say how to test a salvaged part, and refuse unsafe
  reuse such as unknown lithium cells, damaged pressure vessels or medical
  waste.

### Easy use and simple setup

- **Ready:** double-click launchers, desktop shortcuts, portable USB bundles,
  chat, and plain `offgrid home` dashboard and menu.
- **Ready:** setup profiles from one room to a convoy.
- **Ready:** printable plain-language quickstart (`offgrid home guide`,
  `offgrid home guide --html`, `docs/QUICKSTART.md`) and a written
  accessibility review with known gaps (`docs/ACCESSIBILITY.md`). The numbered
  home menu includes the quickstart, local notices, the guided tour, pairing
  and camera checks.
- **Ready:** guided terminal first-run tour (`offgrid home welcome`) that asks
  the place by number or name, saves only the local plan after a confirmation
  screen, and prints what changed and how to undo it.
- **Planned:** a guided desktop first-run wizard and local voice guidance.

### Local security

- **Ready:** security review of changed files, local connection-change watch,
  offline file/folder encryption, honest full-disk encryption plans, signed and
  sealed hub messages, channel alerts with acknowledgements, one-action key
  rotation with decoy keys, live key reload in running hub, sync, fleet and
  pairing servers, fail-closed lockdown and local source blocks, and drone
  status reports (reports only). Rotation also revokes paired devices and
  pending pairing codes; stopped servers are started again by the operator.
- **Ready:** defensive response to misuse is local and lawful: block the
  source, fail closed, record an incident and notice, rotate keys and require a
  local operator to unlock. No remote attack, retaliation or third-party report
  is built. Old files are not securely erased.
- **Ready:** local evidence ledger for incidents and media from any feed or
  person. `offgrid home record`, `incidents`, `pin`, `clear`, `clip`, `share`,
  `sharing`, `limits` and `prune` store source, kind, severity, timestamp,
  share decision and metadata in one SQLite ledger with copied clip files under
  the private `.offgrid/evidence` directory. Unpinned clips cycle oldest-first
  automatically against stored size and age limits; pinned incidents keep their
  clips past cycling until cleared, and timestamps and metadata survive pruning.
  Sharing outside the ledger is refused by default; only after explicit system
  opt-in and an explicit share request does it export a manifest and available
  clips to a chosen folder outside the ledger, recording the decision, time and
  destination on the incident.
- **Planned:** on-device recognition for camera and drone feeds, automatic
  hardware triggers, drone feed recording, and local drone integration for
  lights, tracking and wildlife deterrence. Local camera frame-change motion
  capture is ready; see Footage and incidents.
- **Hard rules for planned work:** recognition is uncertain, so an alert must
  show why it fired. Footage cycles locally under the stored size and age
  limits. Saved incidents can be pinned and cleared. Sharing stays opt-in and
  local; no remote drone command channel and no autonomous force. Decoy
  credentials are tripwires, not guarantees, and key rotation cannot erase
  copies already taken.

### Vehicle and road survey

- **Ready now - local clearance calculator:** `offgrid home survey
  READINGS.json [--save] [--json]` and `offgrid home survey list` evaluate
  local left, right and top clearance readings with uncertainty and a chosen
  safety margin. Each direction shows measured clearance, uncertainty,
  worst-case clearance and margin; the verdict is clear, caution, blocked or
  unknown, and stale or missing readings become unknown. `--save` writes an
  owner-only report under `.offgrid/road_survey`; unsaved checks write
  nothing. It reads a local JSON file only and never captures video, flies a
  drone or controls a vehicle.
- **Planned:** a drone or local sensor on a motorhome or vehicle checks the
  road ahead automatically.
- **Hard rules:** survey data stays on that vehicle's system. Only an explicit
  security alert may be shared, and only when opted in. The driver makes the
  final decision; a clearance estimate is advice, not a guarantee.

### Greenhouse and equipment

- **Ready now - local sensor advice:** `offgrid home greenhouse READINGS.json
  [--limits LIMITS.json] [--json]` checks local temperature, humidity, soil
  moisture and optional water level readings against explicit limits and
  reports advice with fail-safe defaults. Missing, stale or invalid critical
  readings set `fail_safe` with a clear "do not actuate from stale/missing
  data; check locally" instruction. Reports always set `actuation_allowed`
  and `automatic_control` to false: this build advises and never switches
  hardware.
- **Planned:** local greenhouse and equipment control through local hardware.
- **Hard rules:** fail-safe defaults, local-only control, explicit limits, no
  remote actuation from a friend or from a model guess.

### Learning, debugging and doctor in free time

- **Ready:** lesson scan/quarantine/research, explicit sync schedule,
  `offgrid maintain` (with `--idle-only` to run `--improve` only when the
  machine is quiet), idle self-improvement proposals, offline library updates
  you run, and hub help/doctor threads.
- **Ready now - local change notices:** `offgrid maintain` records deduped
  notices in `.offgrid/notices.json` when health changes (failure, changed
  failure set or recovery), when a new improvement waits for approval, and
  when housekeeping changes local state. `offgrid home` shows the unread count
  and recent unread titles; `offgrid home notices [all|ack ID|ack-all]` reads
  or acknowledges them without creating a file on read-only calls. Notices
  are local only: no network alert is sent, and repeated identical state does
  not create spam.
- **Ready now - idle gate:** `offgrid maintain --improve --idle-only` checks
  recent workspace activity and system load before an improvement pass and
  skips it with the reason while you are active. Health checks and housekeeping
  still run every pass. `offgrid/idle.py` holds the gate.
- **Planned:** automatic learning/doctor passes scheduled by OffGrid itself
  with a short alert when something changes; today you start `offgrid maintain`
  or use the operating system scheduler. No silent changes and no alert spam.

### Phone and laptop pairing

- **Ready now - local network pairing:** `offgrid/pairing.py` and `offgrid home
  pair [status|code NAME|devices|revoke ID|dictation [clear]|serve]`. A
  one-time code (default 300 second expiry, usable once) pairs a phone or
  laptop on the same local network through a self-contained browser page; the
  page is not a native app. State in `.offgrid/pairing/state.json` is owner-only
  (mode 0600) and stores token and code digests, never raw tokens or codes.
  Paired devices hold bearer tokens and can read a snapshot of unread notices,
  recent security incidents and recent evidence incidents, and send dictation
  text to a local inbox that OffGrid never executes. There is no remote shell,
  settings change, delete or control.
- **Ready now - shared clip downloads:** when `offgrid home pair serve
  --share-footage` runs, system sharing is on and an incident is marked okay to
  share, a paired device can list and download that incident's saved clips.
  All three gates are required; the server is off until you start it.
- **Ready now - limits:** the page and API use unencrypted local HTTP, so use
  only a trusted private LAN and never port-forward it. Security lockdown makes
  the pairing service fail closed (`503`) and stops the `serve` loop. `offgrid
  security rotate` clears all paired devices and pending codes. Device tokens
  survive server restarts until revoked or rotated.
- **Planned:** a native phone or laptop app, push notifications while the page
  is closed, encrypted pairing transport, and pairing across the internet.
- **Today:** devices that run OffGrid can also join a hub or the compute fleet.

### Footage and incidents

- **Ready now - local evidence ledger:** incidents from any existing feed or
  person can be recorded with `offgrid home record SOURCE KIND [TEXT]` and
  optional `--clip PATH` (repeatable), `--meta KEY=VALUE` (repeatable),
  `--severity`, `--at` timestamp and `--share-opt-in`. Each incident stores
  source, kind, severity, timestamp, text, metadata, pin state and
  per-incident sharing fields in
  `.offgrid/evidence/ledger.db`; clips are copied into `.offgrid/evidence/media`
  with SHA-256 and byte counts. `offgrid home incidents [ID]` reads them back.
- **Ready now - cycling:** unpinned clips are pruned oldest-first when total
  stored clips exceed the stored byte limit or a clip is older than the stored
  age limit. This runs automatically on record, clip attach, clearing a pin,
  changing limits, `offgrid home prune`, ledger open (including `offgrid home
  status` and any `offgrid` command when a ledger exists) and during `offgrid
  maintain` housekeeping; there is no background daemon. A new ledger uses the
  saved place plan's footage limits when a plan exists, otherwise 128 MB and
  14 days; change the stored limits with `offgrid home limits --max-mb N
  --max-age-days D` or by running `offgrid home setup`. Pinned incidents keep
  their clips past both limits until cleared, so pinned clips can hold disk use
  above the cap; `status` reports that plainly.
- **Ready now - pinning and metadata survival:** `offgrid home pin ID` saves an
  incident's clips past cycling; `offgrid home clear ID` clears the mark and
  runs cycling. Pruning removes clip files and marks clip rows pruned with the
  reason and time, while incident rows, timestamps, text, metadata and sharing
  history remain.
- **Ready now - opt-in sharing to a local folder:** sharing is off by default.
  `offgrid home share ID DEST` is refused (and the refusal is logged) until the
  operator explicitly enables the system opt-in with `offgrid home sharing on`
  and the incident is marked okay to share (`--share-opt-in` at record time, or
  added to the share command to mark it just before sharing). A successful
  share writes `incident.json` plus available clips into `DEST/incident-NNNNNN`
  outside the ledger, and records `share_decision`, `shared_at` and `shared_to`
  on that incident. Each share replaces any earlier OffGrid export for that
  incident, so clips pruned since the last share do not linger in the export
  folder; exported files are owner-only (0600) inside an owner-only incident
  folder (0700). A destination inside the ledger, a symlinked incident folder,
  or a folder holding unrelated files is refused. `offgrid home sharing off`
  turns sharing off again. This is a local file export, not network sharing.
- **Ready now - honest status:** `offgrid home status` and
  `offgrid home status --json` report real ledger counts (incidents, saved
  clips, pinned clips, pruned clips, disk used, oldest kept clip) and stored
  limits; a workspace with no ledger yet reports zeros without creating files.
  The read-only queries `offgrid home incidents`, `offgrid home sharing
  status`, `offgrid home limits` without values, `offgrid home prune` with no
  ledger and `offgrid home status` never create the ledger.
- **Ready now - local camera motion capture:** `offgrid/camera.py` and
  `offgrid home camera check` / `watch` use a locally installed `ffmpeg` and a
  local camera device to compare consecutive frames. A frame-change event above
  the chosen threshold, after pixel-delta filtering and cooldown, records a
  motion incident in the evidence ledger with a timestamp and optional short
  clip. Frames and clips stay on the machine and nothing is uploaded or
  streamed. It needs `ffmpeg` and a camera device, is run only when you start
  it, and stops on a time limit, event cap, capture failures, ledger error,
  Ctrl-C or security lockdown.
- **Honest limits:** motion is a frame-to-frame brightness change, not
  recognition. It does not identify people, animals, objects or threats, can
  false-alarm on light or shadow changes, and does not control a camera, light
  or drone. It has not been field-tested on real camera hardware in this build.
- **Planned (needs real hardware and field tests):** on-device recognition,
  drone camera capture, automatic hardware triggers (lights, drones), a
  continuous local ring buffer, and a native phone app. Paired-device clip
  downloads are ready with the three opt-in gates above.
- **Drone capture and recognition are not implemented in this build.** The
  ledger accepts incidents and files from camera motion capture, another feed
  or a person; it does not recognize people, animals or threats.

## Staged delivery

1. **Stage 1 (this build):** local home profile, plain dashboard/menu,
   local evidence ledger with automatic clip cycling, pinning, metadata
   survival, default-refused opt-in sharing and real status counts; companion
   style with honesty still last; safe salvage reminder in prompts; and this
   roadmap.
2. **Stage 2:** expand verified offline libraries and starter guides for
   repair, mechanical/electrical diagnostics, agriculture, construction,
   landscaping, sciences and comfort. Add a printable low-tech quickstart.
   **Partly done in this build:** six project-authored MIT starter guides, the
   printable quickstart (`offgrid home guide [--html]`), the written
   accessibility review and the guided terminal tour (`offgrid home welcome`).
   Full verified external packs and a desktop first-run wizard remain planned.
3. **Stage 3:** local device layer: camera ingestion wired into the existing
   evidence ledger, hardware event clips and triggers, local wake word with
   local speech-to-text, phone pairing over LAN, and an incident alert bus for
   all paired local users. **Partly done in this build:** local camera
   frame-change motion capture into the evidence ledger (`offgrid home camera`),
   LAN pairing with a phone browser page, alerts, dictation inbox and opt-in
   clip downloads (`offgrid home pair`), live key reload in running servers,
   idle-gated maintenance (`offgrid maintain --idle-only`) and opt-in local
   wake-word voice call software with a deterministic simulated backend
   (`offgrid voice call --enable-voice --backend simulated ...`). Recognition,
   hardware triggers, real microphone capture and hardware validation for voice
   calls, native app, push alerts and encrypted pairing transport remain
   planned or hardware-dependent gaps.
4. **Stage 4:** field-tested drone and vehicle road survey on local links only,
   greenhouse/equipment sensors with fail-safe controls, and network delivery or
   paired-system viewing of saved event footage. **Partly done in this build:**
   manual/local road clearance calculator (`offgrid home survey`), advice-only
   greenhouse sensor check with fail-safe defaults (`offgrid home greenhouse`),
   local opt-in folder export and opt-in clip downloads to paired LAN devices.
   Drone and camera hardware capture beyond local motion watch, automatic
   control and field-tested links remain planned.
5. **Stage 5:** community packs and modules, larger mesh scale, and shared
   learning from verified field experience.

Each stage must keep the rules above, add tests, and update the honest status
in the user interface and docs.
