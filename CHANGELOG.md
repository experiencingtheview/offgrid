# Changelog

All notable changes to OffGrid are recorded here.

## [Unreleased]

### Added

- Opt-in local wake-word voice call: `offgrid/voice_call.py` and `offgrid voice
  [status|call|log] [--enable-voice] [--wake-word PHRASE] [--backend
  local|simulated] [--script FILE] [--utterance TEXT] [--call-turns N]
  [--max-calls N] [--json]`. Voice mode is off by default; enable it per call
  with `--enable-voice`, with `voice_call: true` in config, or with
  `OFFGRID_VOICE_CALL=1`. The default wake word is `hey offgrid` and can be
  changed with `--wake-word`, `wake_word` in config or `OFFGRID_WAKE_WORD`.
  The module detects the whole-word wake phrase (ignoring case and punctuation),
  opens a hands-free call, accepts dictated tasks or the local `help` command,
  speaks replies through the audio backend, and records each exchange and result
  in the private local log `.offgrid/voice/calls.jsonl` (mode 0600, folder
  0700). Dictated tasks go through the normal OffGrid team and command policy
  (`--no-shell`, ask or `--auto`). The deterministic `SimulatedAudioBackend`
  reads scripted utterances from lines or JSON, records spoken replies, and
  needs no microphone or network, so the complete flow runs in CI. The
  `LocalMicrophoneBackend` is an honest placeholder that reports microphone,
  speech-to-text and real-hardware validation as unavailable in this build;
  `offgrid voice call --backend local` fails with that explanation and never
  falls back silently. `offgrid voice status` and `offgrid voice log` are
  read-only, the home dashboard and `home status --json` show voice call state,
  and menu option 20 opens the status. Homestead marks `voice_wake` ready with
  the simulated-software summary. Covered by `tests/test_voice_call.py`,
  including a simulated wake word -> conversation -> dictated task scripted
  through a fake local model.
- Live key reload without restarting servers: `SecurityGuard.generation()`
  changes when keys rotate, and running `HubServer`, `SyncServer`,
  `FleetServer` and pairing servers refresh their keys/tokens and replace the
  hub node on the next check instead of requiring a restart. Rotation reports
  `live_reload: true`; `restart_required` stays in the output for old readers
  but only a server that had stopped needs starting again. Environment or
  config token overrides now print a warning in serve paths. Covered by
  `tests/test_live_reload.py`.
- LAN phone and laptop pairing: `offgrid/pairing.py` adds a self-contained
  phone browser page and token-protected JSON API on the local network, and
  `offgrid home pair [status|code NAME|devices|revoke ID|dictation [clear]|serve]
  [--ttl SECONDS] [--port N] [--share-footage]` drives it. One-time codes expire
  and work once; state in `.offgrid/pairing/state.json` (mode 0600) keeps
  digests only; paired devices can read a snapshot of unread notices and recent
  security/evidence incidents and send dictation to a local inbox that is never
  executed. Shared clip downloads need three gates: system sharing on, the
  incident marked okay to share, and `pair serve --share-footage`. Security
  lockdown fails closed (`503`) and stops the serve loop; key rotation clears
  all paired devices and codes; decoy tokens trip the security guard. Honest
  limits: unencrypted LAN HTTP only (trusted private network, never
  port-forward), browser page not a native app, no push notifications, no
  remote shell or control. Home dashboard, menu entry 18 and `home status
  --json` show pairing counts.
- Local camera motion capture: `offgrid/camera.py` and `offgrid home camera
  check|watch [--device ...] [--width N] [--height N] [--interval S] [--seconds
  S] [--max-events N] [--threshold F] [--cooldown S] [--record-seconds S]` use a
  locally installed `ffmpeg` and a local camera device to compare frames with
  pixel-delta filtering, threshold and cooldown, then record motion incidents
  and optional short clips in the local evidence ledger with a local notice.
  Capture stops on time limit, event cap, repeated capture failures, ledger
  errors, Ctrl-C or security lockdown, and frames never leave the machine. It
  is frame-change detection only: no recognition of people, animals or threats,
  no upload, no camera/light/drone control, and not field-tested on real camera
  hardware. `home camera check --json` reports tool and platform readiness;
  menu entry 19 runs check and offers a bounded watch.
- Guided first-run tour and accessibility checks: `offgrid/welcome.py` and
  `offgrid home welcome` (menu entry 17) explain OffGrid in plain lines, ask
  the place by number or name, accept Enter for defaults, stop on `0` at any
  step, save only the local place plan after confirmation, and print what
  changed and how to undo it. `offgrid/quickstart.py` adds
  `accessibility_report()` and `contrast_ratio()` checks used by the tests and
  refreshed `docs/ACCESSIBILITY.md` and `docs/QUICKSTART.md`. The tour turns on
  no camera, drone, microphone or controller.
- Idle-gated maintenance: `offgrid/idle.py` adds `IdleGate` (recent workspace
  activity plus system load) and `offgrid maintain --idle-only` runs the
  `--improve` pass only when the machine is quiet. Health checks and
  housekeeping still run every pass; a skipped pass reports `improvement_skipped:
  "not idle: <reason>"` and does not count as a failure.
- Homestead status now marks `phone_pairing` and `footage_share` as ready
  modules with honest limits, keeps `cameras` planned for smart recognition
  while its summary notes the ready frame-change motion capture, and removes
  the ready pairing modules from profile `wanted_modules` lists.
- One-action key rotation, decoy credentials and fail-closed security response:
  `offgrid/keyrotation.py` adds `offgrid security rotate [--backup-key PATH]
  [--reason TEXT]`, `status`, `lockdown`, `unlock` and `unblock IP|all`, plus
  `offgrid home menu` option 16. Rotation generates a new hub identity, replaces
  sync and fleet tokens, clears hub peers, invites, channels, inbox, alerts,
  outbox and stored fleet peer tokens, optionally rotates a backup signing key,
  refreshes valid-looking decoy keys under `.offgrid/security/honey/` (mode
  0600, digests only in `.offgrid/security/state.json`) and clears lockdown.
  Using a decoy token on hub, sync or fleet, receiving a decoy hub envelope, or
  passing the decoy backup key to `protect` blocks the source for 24 hours,
  locks inbound services closed (`503`), records an incident and local notice,
  and rotates keys again; serve loops stop on lockdown. Lockdown, blocks,
  retired decoys and incidents are bounded, state is private and fails closed
  when corrupt, and symlinked or non-private secret paths are refused.
  `offgrid config` now masks `api_key` and `fleet_token`; the audit checks the
  new private files and reports active lockdown; home status and the dashboard
  show key generation, decoy count and lockdown state. Response stays local and
  lawful (block, lock, revoke, rotate, notify, evidence), and docs state the
  limits: copies already taken are not erased and friends must re-link.
- Local change notices for maintenance and learning activity: `offgrid/notices.py`
  stores a bounded, deduped, owner-only notice list in `.offgrid/notices.json`.
  `offgrid maintain` records notices when health changes, a new improvement is
  waiting, or housekeeping changes local state, without spamming repeated passes;
  notice failures never crash maintenance. `offgrid home` shows the unread count
  and recent titles, and `offgrid home notices [all|ack ID|ack-all] [--json]`
  reads or acknowledges them locally. Read-only calls never create a file and no
  network alerts are sent.
- Bundled offline starter guides and printable quickstart for low-tech use:
  `offgrid/starter_guides/` adds six project-authored MIT guides (mechanical and
  electrical diagnostics/repair, safe scavenging, agriculture,
  construction/landscaping, sciences, honest comfort/humor);
  `offgrid library guides [--install]` lists or installs them offline into the
  library for search/read, with a clear note that they are starter checklists,
  not full verified external packs. `offgrid/quickstart.py`, `docs/QUICKSTART.md`,
  `docs/ACCESSIBILITY.md`, `offgrid home guide` and `offgrid home guide --html`
  add a plain-language terminal guide and a self-contained printable page with
  no JavaScript or external links; the numbered menu gains a quickstart entry.
- Local-only road clearance calculator: `offgrid/road_survey.py` and
  `offgrid home survey READINGS.json [--save] [--json]` / `offgrid home survey
  list` compute worst-case clearance (measured minus uncertainty) and margin
  against a safety margin for left, right and top directions, reporting clear,
  caution, blocked or unknown with honest notes that the driver decides. Saved
  reports go to owner-only `.offgrid/road_survey`; read-only calls create
  nothing; malformed, stale or symlinked input is refused or marked unknown.
  This is a manual/local-reading calculator only; no drone, camera or vehicle
  control is implemented.
- Advice-only greenhouse sensor checks: `offgrid/greenhouse.py` and `offgrid home
  greenhouse READINGS.json [--limits LIMITS.json] [--json]` evaluate local
  temperature, humidity, soil moisture and optional water readings against
  explicit limits. Missing, stale or invalid critical readings set fail-safe
  advice, and every report keeps `actuation_allowed` and `automatic_control`
  false; the module has no network, shell or hardware control path.
- Local evidence ledger for future camera, drone and sensor feeds:
  `offgrid/evidence.py` adds one private SQLite store and copied-media folder
  under `.offgrid/evidence` (a saved place plan's footage limits when one
  exists, otherwise 128 MB / 14 days; stored in the ledger and changed with
  `offgrid home limits --max-mb N --max-age-days D`). `offgrid home` gains
  flat actions and numbered-menu entries (in `offgrid/home_cli.py`): `record
  SOURCE KIND [TEXT] [--clip PATH] [--meta KEY=VALUE] [--severity LEVEL] [--at
  SECONDS] [--share-opt-in]`, `incidents [ID]`, `pin ID`, `clear ID` (`unpin`
  alias), `clip ID PATH`, `share ID DEST [--share-opt-in]`, `sharing
  [on|off|status]`, `limits`, and `prune`. `offgrid home setup` applies the
  plan's footage cycle/keep limits to an existing ledger, and a new ledger uses
  them when created. Unpinned clips cycle oldest-first automatically for total
  size or clip age limits on record, attach, clear, limit change, prune, ledger
  open (any `offgrid` command), status and `offgrid maintain` housekeeping;
  pinned incidents keep their clips past cycling until cleared, while incident
  timestamps, text, metadata and share history survive pruning. Sharing is
  refused by default and logged; it succeeds only after explicit system opt-in,
  an incident marked okay to share (`--share-opt-in`), and an explicit share
  request to a destination outside the ledger. Each share replaces any earlier
  OffGrid export for that incident with owner-only files (`incident.json` plus
  available clips, so pruned clips do not linger) and records decision, time
  and destination on the incident; folders holding unrelated files are
  refused. Read-only queries (`status`, `incidents`, `sharing status`, `limits`
  without values, `prune` with no ledger) do not create a ledger. `offgrid home
  status` and `--json` report real incident/saved-clip/disk-use/oldest-kept
  counts and limits. The ledger does not capture video or run recognition;
  cameras, drones and pairing stay planned in the interface and
  `docs/MISSION.md`.
- Home profiles and a plain-language local hub screen: `offgrid home
  [status|setup|menu]` stores a private `.offgrid/home.json` plan for a room,
  motorhome, property, business, farm, village or convoy. Profiles list ready
  modules honestly and mark cameras, drones, road survey, greenhouse, wake
  word, phone pairing and shared footage as planned, with local-only rules and
  footage cycle/keep limits. `docs/MISSION.md` records the staged roadmap.
  Chat gains a warm, honest companion style (`--no-companion` disables it) that
  stays before the honesty rules; repair prompts add safe salvage guidance.
- Lesson scanning and verifiable-source research before learning is trusted:
  every new lesson from reflection, sync import, hub share or bundle import
  passes a deterministic offline scan (`offgrid/lesson_scan.py`), and the
  agent `remember` tool scans notes too. Automatic clean lessons enter pending
  (agent-tool clean notes stay accepted as before); questionable or
  conflicting lessons (prompt injection, hidden characters, unsafe advice,
  unsupported high-stakes claims, low-trust source, contradictions with
  accepted memory, queue or source budgets) enter quarantine; secret-like
  lessons are dropped and never stored. New
  `offgrid memory quarantine`, `scan` and `research ID [--online]` commands
  inspect and rescan lessons; research cites matched sources with ID/URL,
  excerpt and why. The offline library is used by default; `--online`
  explicitly queries Wikipedia, Crossref and PubMed over HTTPS with keywords
  only, respects `--offline`/`network: deny`, and never auto-accepts. Learning
  flood budgets: 200 pending, 1,000 quarantined, and 25 clean pending lessons
  per new/unaccepted remote source. README documents flags, limits and that
  scan verdicts and keyword matches are not proof.
- `offgrid hub` secure mesh for friends and communities (300 people in 2
  square miles is an example, with no fixed node limit): every node now has
  long-term Ed25519
  signing and X25519 key-exchange keys in `.offgrid/hub/identity.json` (v2
  invites pin the inviter's keys and expire after 7 days; signed join
  handshake). Envelopes are signed and timestamp-checked; private kinds
  (`direct_msg`, `channel_msg`, `alert`, `alert_ack`, `drone_report`,
  `help_answer`, `improve_review`) are sealed with X25519 + HKDF-SHA256 +
  ChaCha20-Poly1305 and plaintext copies are ignored. New `offgrid hub` actions:
  `channel` (create/invite/join/send/read/list/leave for chat and alert
  channels with wardens), `alert` (send/list/ack with info/warning/emergency
  levels and expiries), `drone` (report/list status reports only), `dm`
  (sealed direct message) and `flush` (retry the store-and-forward outbox).
  Durable envelopes are queued for unreachable peers for up to 3 days and
  flushed by `hub serve` every 5 s. Rate limits per peer and per client address
  return HTTP 429; request size, header, inbox, alert, channel message and
  outbox caps bound each node's local storage and queues. There is no fixed
  cap on linked peers, nodes, channel members, wardens or alert
  acknowledgements; envelope ids are kept for the full 14-day acceptance
  window instead of a fixed count. `offgrid/meshcrypto.py` implements the
  primitives with RFC test vectors and no third-party dependencies. README
  documents the threat model, limits and mesh sizing; `offgrid trust` and
  `offgrid security review` report the new hub posture. Security hardening from
  the audit pass: channel invite codes are Ed25519-signed and channel ids bind
  kind, key and owner; alert-channel rosters are signed by the channel owner
  and only the owner can add wardens; non-friend origins are shown as
  `name (unverified <id8>)`; alert acks carry a channel-key HMAC proof; servers
  cap concurrent connections (128), use a 10 s socket timeout and throttle
  handshake attempts; seen ids expire after 14 days and inbox envelope ids are
  unique; direct-envelope outbox entries queue only for a direct recipient.
  Legacy key-less identities and unsigned channel invite codes are upgraded or
  rejected, so old invites, links and channel codes must be reissued.
- `offgrid hub`: a Meshtastic-style friend mesh that links two or more OffGrid
  installations through single-use invite codes and token-authenticated relays.
  Nodes relay hop-limited, deduplicated envelopes, so learning, debugging help
  and self-improvement reviews travel across friends' hubs without a central
  server. `offgrid hub share` sends accepted lessons only and every receiver
  imports them as pending; `ask`/`inbox`/`show`/`answer` run help threads;
  `share-improve`/`review` collect advisory friend verdicts that show in
  `offgrid improve show` and never apply code. `peers`, `ping`, `discover`
  (LAN UDP beacon), `status`, `serve` and `join` complete the workflow.
  `--offline`/`network: deny` blocks every network action; plain HTTP needs
  `--allow-http`/`hub_allow_http`; tokens and message bodies never reach the
  event log. `offgrid trust`, `offgrid security review` and `offgrid security
  map` report hub links and ports.

## [0.1.0] - 2026-11-08

### Added

- `scripts/apply_tests_ruleset.py`: idempotently applies (or updates) the `Tests`
  ruleset that requires every Tests job on the default branch. Run it once the
  repository's GitHub plan supports rulesets for private repositories; supports
  `--dry-run` and derives `OWNER/REPO` from the origin remote.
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
- the local user's primary loyalty is now a fixed invariant. Config files,
  `OFFGRID_PRINCIPAL`, direct `Config` values, and prompt builder inputs cannot
  rename or supersede the principal; the local caretaker remains second. A
  regression test covers file, environment, override, direct-config, prompt,
  posture, and continuity-kit paths. A config file or `OFFGRID_PRINCIPAL` that
  sets `principal` now produces a startup warning on stderr, visible even with
  `--quiet` or `--json`, explaining that the value was ignored because the
  principal is fixed.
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
