# OffGrid

> **Beta software — use at your own risk.** OffGrid is free and open source
> (MIT License, see `LICENSE`), and use is subject to our
> [Terms of Use](TERMS.md). OffGrid is **not** a certified alarm, medical,
> or emergency system and is never a substitute for listed detectors or 911.
> Name and logo: see [NOTICE.md](NOTICE.md). Privacy: local-first, no
> account, no telemetry — your data stays on your hub.

[![Tests](https://site-936361bbc8d4492da54f8727d27c6b06.freebuff.page/badge.svg)](https://site-936361bbc8d4492da54f8727d27c6b06.freebuff.page/status)

**Project homepage:** [site-936361bbc8d4492da54f8727d27c6b06.freebuff.page](https://site-936361bbc8d4492da54f8727d27c6b06.freebuff.page)

A **free, offline, multi-agent coding team** that runs on your own machine — from a laptop, or off a USB stick with no internet at all.

One local language model, split into a small engineering team that plans the work, writes the code, reviews it, runs the tests and reports back. No account, no API key, no subscription, no telemetry, no cloud.

OffGrid has a voice: witty, warm and brief. It makes a light joke when the work allows one, supports the next step without flattery, and drops the humor when a fact, a risk or a failure needs a plain sentence. The voice runs through the lead and the chat-only hub; the internal agents stay plain.

```console
$ offgrid run "add a /health endpoint to app.py and cover it with a test"
  OffGrid  offline coding team  ·  dry wit, on your side
  model qwen2.5-coder-7b @ http://127.0.0.1:8080/v1
  task: add a /health endpoint to app.py and cover it with a test
------------------------------------------------------------------------
  planner · splitting the task
           add a health check endpoint
             1. [coder] implement /health in app.py
             2. [tester] add a test for the endpoint
------------------------------------------------------------------------
    team · executing plan
    coder · who writes and edits the code
        > read_file app.py
        < ok app.py lines 1-42 of 42
        > edit_file app.py, ...
        < ok updated app.py (58 lines, 1620 bytes)
        > finish added the /health route returning {"status": "ok"}
  reviewer · reviewing the change
  ok reviewer approved
  tester · verifying with the shell
        > run_command python3 -m pytest -q
        < ok 12 passed in 0.31s

  Added a /health endpoint that returns {"status":"ok"}, plus a test — small step,
  but now the server can tell you it is still standing.
  Files: app.py, tests/test_health.py
  Verified: python3 -m pytest -q -> 12 passed
  Nothing else needed.

  ok 2 file(s) changed: app.py, tests/test_health.py
  ok verified with `python3 -m pytest -q`
  9 model calls, 14 tool calls, 6.2k tokens, 1m04s
```

That transcript is the shape of every run. The model is whatever you have locally; the team is OffGrid.

---

## Why this exists

Cloud coding agents are excellent and they cost money, need a connection, and send your code to someone else's computer. OffGrid is the opposite trade: a smaller brain, but it is yours, it is free, it works on a train, and your code never leaves the folder you point it at.

The interesting part is not the model — it is the **orchestration**. A 7B model asked to "add a health endpoint and test it" wanders. The same 7B model asked to *implement one step*, then *review a diff*, then *run a test command* does solid work. OffGrid does that splitting for it.

## What you get

| | |
|---|---|
| **Free forever** | local weights, no API keys, no quotas, no per-token bill |
| **Offline** | refuses non-localhost endpoints by default; `--offline` blocks network tools outright |
| **Balances model calls** | round-robin across multiple OpenAI-compatible endpoints, with per-call failover; the loopback rule still applies |
| **Multi-agent** | planner, coder, tester, reviewer, analyst, lead — separate prompts, tools and turn budgets |
| **Real edits** | writes files, applies targeted edits, searches the repo, runs commands, reads git state |
| **Self-checking** | reviews its own diff, then runs your test command and fixes failures |
| **Remembers** | durable notes with confidence and provenance; a project's verify command is learned once |
| **Spots patterns** | deterministic insights count repeated words, phrases and warnings in memory; no model needed |
| **Caches lookups** | repeated library and memory searches reuse a bounded process-local cache; edits invalidate it |
| **Shares learning** | accepted notes only, explicit peers and token; incoming lessons stay pending for review |
| **Carries knowledge** | offline library of survival, medicine and coding references it can search |
| **Slims images** | lossless PNG recompression and optional JPEG metadata stripping; no Pillow or cloud service |
| **Researches online** | open-licensed source research only with `--online`; you approve every offline copy |
| **Admits ignorance** | the honesty rule is in every prompt, every tool and the test suite |
| **Portable** | pure Python 3.9+ standard library; build a USB bundle with a bundled runtime and model |
| **Talks** | speaks replies and, with local Whisper or Windows SAPI, listens to you for hands-free chat |
| **Local devices** | read sensors and gauges, diagnose faults, and control lights, relays and thermostats through Home Assistant, HTTP or Modbus; read-only until you opt in |
| **Mechanic** | save vehicles, generators, appliances and electrical equipment with model, serial and VIN; get a safe first plan and official manual lookup |
| **Build guides** | turn a saved tutorial transcript into a draft checklist of steps, parts, tools, warnings and safety checks; no model or network |
| **Signal hardware** | with a connected Flipper Zero, read RFID/NFC/iButton/IR and receive Sub-GHz; read-only except one explicitly authorized IR send |
| **Command center** | laptop control terminal with on-demand embedded model, model proof and fit card, project learning, My manuals, coding workbench, security actions, read-only drone data, field mode, encrypted backup, offline USB field packs, and an optional trusted LAN peer (off by default) |
| **Safe-ish** | writes confined to the workspace, destructive commands refused or gated, shell policy per run |

---

## One app: OffGrid Studio

`offgrid studio` puts the whole team in one local browser page. It serves a
customized copy of llama.cpp's MIT server web UI, branded OffGrid, with a Team
panel that shows the current roster and workspace. While that data loads, the
badge and panel show skeleton placeholders instead of an empty box. The team
poll refreshes every 30 seconds but only writes changed text and panel markup,
so an unchanged poll does not re-render the panel. Search
fields update their text immediately, then wait 150 ms before filtering, so
typing does not run the filter on every keystroke. The optional PDF.js worker
ships as a separate chunk and is fetched only when a PDF is opened. Chat
attachment thumbnails, PDF pages and inline tool images load lazily and decode
asynchronously; an opened full-size preview stays eager so it appears at once. The non-critical badge script is deferred with low fetch priority, so it does
not compete with the chat app's startup. Static
Studio files are kept in a process-local cache with ETags, so a repeat load
revalidates with `304 Not Modified` instead of rereading the bundle. The
hand-written Studio and website CSS/JS ship as minified `.min` assets; their
readable source files remain alongside them. Rebuild the Studio assets with
`npx esbuild offgrid/web/offgrid.js --minify --outfile=offgrid/web/offgrid.min.js`
and
`npx esbuild offgrid/web/offgrid.css --minify --outfile=offgrid/web/offgrid.min.css`.
The conversation sidebar renders the newest 20 chats and reveals older ones in
batches, keeping the active chat visible. JSON API responses use gzip when the
client accepts it, and gzip request bodies are accepted with the same 1 MB
decompressed-size limit. A message runs through the same planner, coder, reviewer, tester and lead as `offgrid run`; custom agents
from `.offgrid/agents.json` are included.

```console
python3 -m offgrid studio
# open http://127.0.0.1:8099/
```

Start llama.cpp, Ollama or LM Studio first, exactly as for the terminal. The
page is local-only by default. Binding to a LAN interface needs an access key;
prefer a private file (`offgrid studio --host 0.0.0.0 --access-key-file
.offgrid/studio.key`, mode `0600`), or use `--access-key` / the
`OFFGRID_STUDIO_KEY` environment variable. Studio prints a plain URL and asks
for the key on a local sign-in page: the key is never placed in the URL. The
sign-in sets a separate random HttpOnly, SameSite session cookie with a
30-minute idle timeout, an 8-hour maximum, and **Log out** revocation. Failed
sign-ins are rate-limited per client address. Loopback Studio without a key
still opens directly, and API clients may continue to use
`Authorization: Bearer <key>`. Use `--auto` only when you want the team to run
shell commands without asking; the normal command policy still refuses the
dangerous ones. The interface is derived from llama.cpp (MIT); see
`offgrid/web/NOTICE` and `offgrid/web/LICENSE.llama.cpp`.

## Command Center: a laptop control terminal

`offgrid command` opens the **OffGrid Command Center** on a local loopback
address. It is a single offline page for the whole machine: first-run system
limits (RAM, disk, CPU threads, graphics, model size), an app-owned embedded
model that loads only when needed, an interactive learning game, the hub,
security checks and safe drone planning, the information library, and a coding
workspace. It does not need Ollama or a cloud account. The embedded model is a
pinned `llama.cpp` engine and GGUF file managed by OffGrid; nothing is
downloaded or started until you click to allow it.

The **Learn** game teaches coding, survival, scavenging, mechanical work,
electrical safety, agriculture, homesteading, and other topics. Topics are not
limited: add any subject you want. The game orders lessons from your goals,
local context, current mastery, spaced review, and your own chosen order. The
local AI generates richer lessons when the model is running, with a built-in
offline lesson bank as a safe fallback. Lessons are interactive, with hints,
explanations, XP, levels, streaks, and a final challenge. See
[docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md) for setup, all sections,
state paths, safety limits, and troubleshooting.

Recent follow-up tools make the Command Center useful in the field. You can
run a real **model proof** that saves a fit card and watch a **live resource
guard** while the model runs. **Chat** keeps local saved chat threads with
rename, delete, Markdown export, and a resume card for the active lesson.
A global local search finds topics, lessons, manuals, notes, and field cards.
**Learn** supports projects, practical field tasks, teach-back, spaced review,
and source citations, plus topic progress, weak-spot clearing, a review
planner, practice drill filters, cancelable AI requests with offline fallback,
and custom topic edit, archive, and delete. **Library** can import your own
manuals (text, Markdown, HTML, EPUB, and PDF with a local `pdftotext`
extractor) and cite file and page or line; it also has a notes manager with
tags and related items plus batch manual import. **Coding** has a workbench
that shows a before/after diff, applies or rejects it with your confirmation,
runs safe tests, and keeps undo points, plus a hint-only mode and confirmed
file tree open, create, rename, and delete actions. **Security** offers
previewed, reversible actions, a fixed safety evaluation suite, and dated
report export. Drones can read a read-only telemetry snapshot from a
private-LAN bridge, show its freshness, export a mission report, and never
send flight commands. A **Field mode** view has emergency cards, local speech,
voice commands, printable cards, audio speed, a read-only local voice label,
large text, and a low-power pause for heavy work. **Hub** shows paired-device activity
and filters guard events. **System & Model** adds encrypted backup and restore,
model disk use and removal, a last-backup reminder, USB field packs, and an
optional trusted private-LAN peer that is off by default. Shareable view links
and keyboard, screen-reader, and mobile improvements cover the whole page.
All of this stays local; coding changes, restores, actions, and removals still
need explicit confirmation. New follow-up controls add Chat stop with server-side
cancel, retry, edit, and a memory meter; background model downloads with
disk-space plans, speed, ETA, resume, progress, cancel, and partial-file
cleanup; readiness and storage reports that can be copied with private paths
masked; local cleanup of partial downloads and expired trash; local trash
preview, 30-day expiry, and undo toasts for notes, manuals, and chats;
printable field packets with contents lists and page breaks; backup change
tracking, verification, capped previews, and mixed-restore warnings; disk-backed
note drafts, one-step note undo, and conflict warnings; a read-only Coding Git
view; and an installable `/phone/field/` Field page with a pairing QR test and
update notice. Automated tests use fakes for these features; run
`python3 scripts/control_followups_smoke.py` for an offline API smoke check,
`node scripts/control_browser_check.mjs` with Edge or Chrome for a real-browser
check, run `offgrid model-proof` on each real computer, and follow
`docs/PHONE_FIELD_CHECKLIST.md` on a real iPhone and Android phone. The latest
follow-ups add streamed local chat replies with partial words and Stop, local
source citations with Save answer as note, a pre-restore safety backup,
backup reminder and rotation settings, an optional no-recovery private lock
for notes and chats, field freshness warnings, a one-click Field kit, model
health inspection and named-file repair, and a masked support bundle export.
Newer additions add field pack updates that reuse verified models, a Windows
owner-only ACL check for `.offgrid` state, accessible-name and phone-width
checks in the real-browser check, and an offline coding benchmark.

```console
offgrid model-proof [--model KEY] [--allow-download]
offgrid field-pack build|verify|describe|list|install|update ...
offgrid command-backup create|inspect|preview|restore ...
offgrid safety-eval [--json]
offgrid library import FILE [--title NAME]
```

`offgrid command-backup` takes the passphrase from a prompt, a private file,
or an environment variable, never a normal argument. See
[docs/MODEL_PROOF.md](docs/MODEL_PROOF.md),
[docs/FIELD_PACK.md](docs/FIELD_PACK.md),
[docs/RUNTIME_UPDATE.md](docs/RUNTIME_UPDATE.md),
[docs/WHATS_NEW.md](docs/WHATS_NEW.md),
[docs/COMMAND_BACKUP.md](docs/COMMAND_BACKUP.md),
[docs/SAFETY_EVAL.md](docs/SAFETY_EVAL.md),
[docs/MODEL_KITS.md](docs/MODEL_KITS.md),
[docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md) for the round-two, scavenging and round-five field tools,
and [docs/REAL_DEVICE_PROOF.md](docs/REAL_DEVICE_PROOF.md) for the phone hub
real-device checklist, and [docs/PHONE_FIELD_CHECKLIST.md](docs/PHONE_FIELD_CHECKLIST.md)
for the real-phone Field page checklist. To measure task quality with a real
local model, run `python3 scripts/offline_coding_benchmark.py --endpoint
http://127.0.0.1:8080/v1`; see [docs/CODING_BENCHMARK.md](docs/CODING_BENCHMARK.md).

```console
offgrid command
```

## Round-two field tools

Nine local, offline tools keep everyday rig work plain and safe. Nothing here
needs an account, an API key, the internet, a price or a checkout. Automatic
actions are logged to `.offgrid/field/actions.json` and shown in the daily
digest.

```console
offgrid update check|apply|rollback PACK       check, verify signature, update, roll back on failure
offgrid health [check|record-tests]             one honest 0-100 score and top three fixes
offgrid digest [show|review|record]             what OffGrid did while you were gone
offgrid guardian [status|setup|run|override|thresholds|on|off]  freeze and leak alerts, optional valve shutoff
offgrid power [add|list|log|status|service|config|autostart|manual-stop]  generator hours, fuel trend, safe autostart
offgrid voice [status|enable|disable|listen|command|say]  local wake word and five offline voice commands
offgrid convoy [create|invite|join|status|share|send|inbox|revoke|leave]  paired rigs share alerts and location
offgrid parts [add|list|show|search|remove|export|export-all|import|recycling]  salvaged parts library with safety flags and recycling guidance
offgrid repair [start|answer|show|list|close]    guided offline repair with safety stops and manual citations
```

Unknown readings stay unknown and never count as green. Autostart, automatic
valve moves and voice listening are off by default. Convoy sharing is off by
default and every share can be revoked. Repairs stop and ask for help on
gas, mains electricity, lithium batteries, fuel systems, brakes and other
safety-critical work. Sensor and valve flows are simulator-tested only; no real
hardware is claimed. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).

## Round-five field tools

Ten more local, offline tools extend the same field set. They stay free, local
and offline, with no account, API key, telemetry or cloud. Every safety
explanation names what the hazard is, how to spot it, a safe procedure, a
stop-and-get-help line and an official source. Unknown readings stay unknown.

```console
offgrid translator [list|show|search|translate|categories|say|listen]  Spanish/English phrasebook, local speech only
offgrid tools [add|list|show|lend|return|condition|overdue|mesh|status]  tool ledger, due dates, condition photos, consent-based mesh
offgrid weather [setup|record|sample|run|forecast|alerts|history|sources|status]  local history, trend estimate, frost/wind/arroyo cues
offgrid greenhouse [setup|reading|sample|evaluate|status|autopilot|override|crop-add|crop-list|crop-done|sources]  vent/fan/water plan, frost alarm, crop calendar
offgrid medical [init|add|show|status|set-directive|share|sources]  encrypted local medical vault, owner-confirmed QR share
offgrid livestock [setup|fence|trough|movement|coyote|heat|check|status|patterns|sources]  fence, trough, movement, coyote and heat alerts
offgrid seeds [planting-add|planting-list|germination|yield-add|yield-list|lot-add|lot-list|viability|swap-add|swap-list|swap-done|summary|sources]  seed, germination, yield, viability and swap ledger
offgrid workshop [check|setup|camera|sources]  workshop safety spotter with why, safe setup and get-help lines
offgrid camp [create|add-rig|set-spot|reserve|quiet|perimeter-add|status|plan|sources]  shared resources, layout, quiet hours and perimeter
offgrid story [add|list|show|search|transcribe|backup|verify|restore|backups|status]  local oral history keeper with owner backups
```

Greenhouse autopilot, medical QR sharing and tool mesh sending are off or
owner-confirmed by default. The workshop spotter does not run a built-in vision
model; it uses structured observations or an injected local detector. No real
sensor, radio or speech hardware is tested or claimed. See
[docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).

## Round-seven field tools

Ten more local, offline tools extend the same field set. They stay free, local
and offline, with no account, API key, telemetry or cloud. Safety explanations
keep the hazard, how to spot it, a safe procedure, a stop-and-get-help line and
verified official sources. Priority heat/cold survival and first aid voice
coach came first.

```console
offgrid sky [setup|stars|planets|iss|catalog|safety|sources]  offline star, planet and ISS guide
offgrid soil [test-add|test-list|photo-add|show|interpret|amendments|amendment-check|sources]  soil tests and scavenged amendment safety
offgrid sound [enable|disable|status|record|import|list|show|search|play]  consent-based local sound library of place
offgrid water [add-source|list|plan|treatment|guidance|citations]  emergency water source notes and treatment
offgrid survival [assess|heat|cold|sources]  sourced heat index, wind chill and cold survival coach
offgrid market [item-add|item-list|item-show|price-set|quantity-set|label|labels|sale|sales|summary|rules|sources]  owner-priced inventory, labels and sales ledger
offgrid interchange [add|list|show|search|fit|safety|summary|sources]  salvage vehicle parts notes with safety warnings
offgrid quiet [enable|disable|schedule|override|clear-override|status|check|sources]  quiet hours for non-urgent OffGrid notices only
offgrid first-aid [list|start|next|previous|repeat|stop|status|listen|sources]  hands-free sourced first aid voice coach
offgrid sleep [dream-add|dream-list|dream-show|dream-search|sleep-add|sleep-list|summary|coach|habits|sources]  local dream journal and sleep coach
```

Quiet hours never touch physical smoke or CO alarms and critical alerts always
pass. Microphone recording needs consent and can be revoked. First aid steps are
general guidance, not hands-on training or a dispatcher. The night sky guide
never downloads a TLE; ISS passes need a local TLE file. The market tool has no
price database, checkout, payment or publishing; you type your own label price.
See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).

## Round-eight phone-hub field tools

Five more local, offline tools follow the phone-hub plan. They stay free and
local, with no account, API key, telemetry or cloud. No earlier tool is
replaced.

```console
offgrid angel [setup|enable|disable|add-signal|signals|observe|checks|check|acknowledge|alerts|status|safety|sources]  consent-based baseline monitor with a gentle voice check before escalation
offgrid land-time [enable|disable|capture|list|show|search|voice-search|cycle|status|sources]  local NPU-tagged land events with routine cycling and metadata voice search
offgrid telepathy [share|position|send-status|send-pin|send-town|receive|peers|pins|flush|inbox|outbox|status|sources]  mesh positions, status and pins with store-and-forward and honest last-heard times
offgrid blackout [share|press|resolve|post|board|receive|flush|drill-start|drill-end|drill-status|peers|status|safety|sources]  neighborhood blackout board on the same mesh kit, with drills
offgrid house-heal [detect|reroute|guide|step-done|swap-add|verify|show|list|status|safety|sources]  detect-reroute-guide-verify home recovery with photo-verified swaps
```

Guardian Angel refuses cameras in private spaces and needs consent. It never
claims to call anyone; after the gentle voice check and grace period it marks a
person to call. Land-time uses an injected local NPU tagger or says none is set
up, and archived routine events are never deleted. Telepathy and Blackout reuse
the existing convoy pairing and radio, show honest last-heard times, and do not
promise delivery. Blackout real reports are blocked during drills. House-heal
stops for gas, CO, fire, smoke and electrical hazards, refuses backfeed, and
records a photo swap as verified only when both photos are hashed and the owner
confirms. No real NPU, camera, microphone or radio hardware is tested. See
[docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).

## Round-nine field follow-ups

Ten more local, offline field tools extend the same set. Priority item 4,
Emergency Shelter Builder, was built first. They stay free and local, with no
account, API key, telemetry or cloud. No earlier tool is replaced and no
learning content is included.

```console
offgrid shade [sun|shadow|design|list|show|status|safety|sources]  sun-path and passive cooling shade designer
offgrid graywater [source-add|source-list|source-show|use-add|use-list|use-show|status|rules|safety|sources]  safe gray water reuse planner with local rule notes
offgrid tracks [identify|catalog|show|photo-add|observations|safety|sources]  animal track and sign possible-match guide
offgrid shelter [create|material-add|plan|check|verify|show|list|status|safety|sources]  scavenged emergency shelter planner with structural safety checks
offgrid meds [add|list|show|take|forecast|storage|status|safety|sources]  local medication schedule, supply forecast and storage warnings
offgrid commons [unit-add|unit-list|unit-show|temp|power-out|power-back|item-add|item-list|item-show|take|status|safety|sources]  community fridge/freezer inventory and food-safety log
offgrid roof [start|observe|photo-add|check|verify|show|list|status|safety|sources]  roof and leak inspection log with fall and electrical safety
offgrid water-witch [site-add|site-list|site-show|assess|dowsing-note|status|safety|sources]  honest groundwater clues without dowsing claims
offgrid explorer [setup-child|enable-child|disable-child|children|child-show|child-view|quest-add|quest-start|quest-list|quest-show|quest-tick|quest-approve|parent-note|parent-log|status|safety|sources]  parent-visible kid-safe quest log
offgrid town-run [home-set|stop-add|stop-list|stop-show|stop-done|plan|status|safety|sources]  local errand stop planner with a nearest-neighbor heuristic
```

Shelter plans use scavenged materials for temporary weather protection only and
never certify a safe room or structural safety. Shade positions are approximate
and offline. Graywater does not know your local rules and excludes kitchen,
dishwasher and toilet water. Tracks gives possible matches only and never
approaches wildlife. Meds sends no reminders and orders no refills. Commons has
no prices or payments and does not inspect food. Roof records owner
observations, stops for water near electricity, smoke or structural danger,
and never certifies a roof. Water-witch uses real USGS landscape clues and
states plainly that dowsing has no proven scientific basis. Explorer needs
explicit parent consent, has parent-approved quest checklists and no learning
content, location tracking or chat. Town-run is a heuristic over owner-entered
grid points with no maps, traffic or road data. See
[docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).

## Round-ten Tier 2 phone-hub follow-ups

Five more local, offline tools follow the Tier 2 phone-hub plan, in build order:
Mesh Internet, Garden, Swarm, Guardian Overwatch MVP and Wi-Fi Sensing
research. They stay free and local, with no account, API key, telemetry or
cloud. No earlier tool is replaced and no duplicate tool is added.

```console
offgrid mesh-internet [configure|status|key-create|key-list|key-verify|key-revoke|peer-add|peer-list|peer-show|peer-revoke|peer-reconsent|peer-block|peer-unblock|quota-set|quota-report|route-add|route-list|route-disable|failover|bundle-publish|bundle-list|bundle-show|relay-bundle|receipt-add|bundle-quarantine|bundle-unquarantine|report-add|reports|safety|sources]  local mesh keys, routes, bundles and abuse controls
offgrid garden [add-planting|planting-list|planting-show|forecast|succession-plan|succession-apply|harvest-add|harvest-list|harvest-summary|preserve-plan|preserve-list|preserve-show|status|safety|sources]  harvest forecast and preservation safety planner
offgrid swarm [map-create|map-list|map-show|brief|cell-mark|marker-add|unit-add|unit-list|unit-show|unit-brief|unit-revoke|unit-reconsent|task-add|task-list|task-show|plan-sequential|plan-coordinated|task-complete|task-release|status|safety|sources]  local team mapping, sequential and coordinated task planner
offgrid overwatch [person-add|person-list|person-show|person-revoke|person-reconsent|beacon|beacon-history|check|review|drill|last-known|contact-set|contact-plan|status|drone-note|drone-command|safety|sources]  consent-based check-in, inactivity and last-known log with drone legal notes
offgrid wifi-sensing [study-enable|study-disable|study-reconsent|study-list|study-show|calibrate|calibration-status|event-log|event-list|event-show|feedback|summary|needs-review|drift-check|report|claims-check|research-note|status|safety|sources]  Wi-Fi sensing research notebook with calibration and false-alarm honesty
```

Mesh-internet keeps local access keys only as salted PBKDF2 hashes, returns a
new key once, needs peer consent, disables routes and quarantines bundles on
block, and hides the Convoy channel key. Garden uses owner-entered days to
maturity, refuses boiling water canning or electric multi-cookers for low-acid
food, and requires tested recipes. Swarm maps a grid first, then plans one task
at a time or coordinates consenting people with no duplicate tasks or cells; it
controls no drone or robot and does no live tracking. Overwatch records
consent-based beacons, inactivity windows and owner-entered last-known labels,
sends no messages, and gives FAA drone legal notes while refusing drone
commands in this MVP. Wi-Fi-sensing is a research notebook only: no radio or
CSI access, owner-entered calibration, unverified events, false-alarm rate from
owner feedback only, and strict refusal of medical or fall claims. See
[docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).

## Round-eleven Tier 2 continuations

Post-MVP local follow-ups extend the five Round-ten Tier 2 tools. They add no
account, API key, telemetry, cloud call, upload, price, checkout, hardware
control or deletion.

```console
offgrid mesh-internet failover [DESTINATION]
offgrid mesh-internet receipt-add BUNDLE_ID --peer PEER --status delivered|failed
offgrid garden succession-plan "Green beans" --start 2026-05-01 --days 60 --interval-days 14 --rounds 4
offgrid swarm brief MAP_ID
offgrid overwatch review [PERSON]
offgrid overwatch drill PERSON --now 2026-07-01T12:00:00+00:00
offgrid wifi-sensing drift-check --study STUDY_ID --tolerance 0.25
offgrid wifi-sensing report --study STUDY_ID
```

Mesh-internet records owner-entered delivery receipts and reports active and
inactive routes, active consented peers and stuck bundles without rerouting
automatically. Garden plans staggered succession rounds from owner-entered
maturity days and shows harvest-window overlaps. Swarm prints a local handoff
brief of open and active tasks, hazard or blocked cells, needs-help cells,
consenting units and markers. Overwatch reviews each plan for missing steps
and late check-ins, and drills a check at a chosen time without changing state
or sending messages. Wi-Fi-sensing compares owner-entered calibration runs
against an owner-set tolerance and gives an unverified local report with a
false-alarm rate from owner feedback only. See
[docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).

## Round-twelve Tier 2 continuations

A second post-MVP follow-up batch extends the same five Round-ten Tier 2 tools.
It stays local, offline and free, with no account, API key, telemetry, cloud
call, upload, price, checkout, hardware control or deletion. It also keeps the
review fixes: Overwatch `review` now exits with status 1 when a late check-in
alert exists, `failover` treats `all` and `broadcast` as no destination filter,
Wi-Fi feedback notes refuse medical claims before storing, and the five tools
use one shared safety-text formatter for their safety blocks.

```console
offgrid mesh-internet quota-report [PEER]
offgrid garden succession-apply "Green beans" --start 2026-05-15 --days 60 --interval-days 14 --rounds 4
offgrid swarm unit-brief UNIT_ID
offgrid overwatch beacon-history PERSON
offgrid wifi-sensing needs-review [--study STUDY_ID]
```

Mesh-internet shows per-peer bundle quota use for the current window. Garden
saves every round of a succession plan as a planting in one write and refuses
without changes if the record limit would be exceeded. Swarm prints one unit's
active tasks, cell status and hazard cells on the task maps. Overwatch lists
one person's owner-entered beacon history with check-in gaps and late gaps.
Wi-Fi-sensing lists events that still need owner feedback for honest counts.
See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).

## Round-eleven priority-five field follow-ups

Ten local, offline tools cover ice and snow load, shared laundry, road and
trail reports, elder skill demonstrations, battery thermal watch, cistern
disinfectant coaching, an opt-in neighbor skill map, seasonal migration
planning, scrap metal sorting and night power load priorities. They stay free,
local and offline with no account, API key, telemetry, cloud call, upload,
price, checkout, hardware control or deletion. Consent is explicit and
revocable for laundry names, elder records, neighbor entries and road report
sharing. Road reports share only through a paired convoy mesh with consent.
Each hazard has a why, recognition, safe procedure, stop line and
verified official sources. See [docs/FIELD_TOOLS.md](docs/FIELD_TOOLS.md).

```console
offgrid ice-load site-add "Cabin roof" --limit-psf 20
offgrid laundry reserve --machine MACHINE_ID --person Ana --start 09:00 --end 10:00 --consent
offgrid road-report report "Creek crossing" --condition flooded --confidence high --observed-at 2026-12-25T14:00:00Z
offgrid heritage elder-add "Elder One" --consent --consent-by "Elder One"
offgrid battery-watch reading-add --pack PACK_ID --temp-c 30
offgrid tank-coach plan --tank TANK_ID --water-gallons 400 --reason evacuated --label-confirmed --treatment-isolated
offgrid neighbor-skills neighbor-add Sam --consent --consent-by Sam --skills cooking
offgrid migration plan-add "Winter move" --from "North camp" --to "South camp" --depart 2030-01-10 --return 2030-03-10
offgrid scrap-metal identify --item ITEM_ID
offgrid night-power plan --at 23:00
```

## Property and rig control

The same team can read a property's sensors and gauges and, when you explicitly
allow it, switch lights, relays, pumps and thermostats. For Home Assistant, open
the **Home** button in Studio. The Home tab starts with three fixed safe-outcome
recipes (freezer too warm, porch light at sunset, leak sensor wet), each with a
plain-language preview and an Enable button. Each card also shows whether its
automation is **active**, **missing**, or **unverified** in Home Assistant and
when that state was last checked, including when Home Assistant is unreachable.
OffGrid marks the automations it creates and refuses to overwrite or delete an
automation it cannot confirm it owns; active cards have a **Remove** button that
deletes only the managed automation and clears its local record. The guided
setup below them tests
the connection, lists supported entities, shows a dry-run preview of the exact
devices and access it would add, and writes the private registry and token file
only after you confirm. It defaults to read-only, omits locks/covers/climate, and
preserves existing devices and policy. **Undo this connection** restores the
previous registry and removes that connection's token; it refuses if either was
edited afterward.
The **Training** tab manages the local training suite without the CLI. It edits
and saves the setup, runs one cycle, shows the last run's failed checks and the
changes since the previous run, plots recent file and lesson counts, and lists
pending `training:*` lessons with **Accept** and **Reject** buttons. It uses the
same config file, workspace confinement, command policy and review gate as
`offgrid training`; the panel is not a bypass.
For a phone on the same Wi-Fi, open **Phone** in Studio and show the one-time
QR code. The separate local page has no cloud account, exposes only home status
and the lights/fans/simple switches you enabled, and is revoked by **Stop phone
access**. Its manifest and service worker make it installable where the browser
allows it; a plain LAN URL may only offer an Add to Home Screen shortcut, while
the full install prompt needs HTTPS. **AR field** on the phone page overlays the
components and hardware found on this computer and the configured Wi-Fi devices
on the phone camera. It is a network health HUD, not a physical locator: Wi-Fi
discovery provides identity and readings, not a bearing, so the labels are not
anchored to a wall or room. Tap a label to open a read-only diagnostic sheet
with every point, range check, warning and endpoint; **All** lists everything,
including components beyond the eight on-screen labels. The agent tools remain
read-only there, and a phone cannot write to a device from AR. Browsers only
allow a live camera from a secure origin, so a plain `http://192.168…` page
shows **Take snapshot** (the phone's own camera intent) and offers **Enable
live camera** when `openssl` is available. That starts an opt-in local HTTPS
view on port 8791 with a private self-signed certificate; accept the browser's
one-time warning, then allow camera access. The certificate and key stay in
`.offgrid/phone-tls/` and are never sent to the phone. Devices are declared in
`.offgrid/devices.json`; the agents get `devices_list`, `device_read`,
`device_diagnose` and `device_set` tools. Three adapters cover most off-grid
gear: Home Assistant (thousands of local integrations), direct HTTP JSON
(Tasmota, ESPHome, Shelly, custom controllers) and Modbus TCP (solar inverters,
charge controllers, PLCs). A simulator is included for testing without
hardware.

```console
python3 -m offgrid devices list
python3 -m offgrid devices read cabin battery
python3 -m offgrid devices diagnose cabin
python3 -m offgrid devices set cabin porch_light on --yes
```

Reads are always allowed. Writes are **read-only by default**; enable `ask` or
`auto` only after testing in read-only mode. Numeric points need a declared
`min`/`max`, and locks, covers, heaters and similar points also need an explicit
dangerous-point opt-in. Every write is range-checked, attempted against the real
device, verified with a read-back where possible, and appended to
`.offgrid/devices-audit.jsonl` before anything is sent. Device URLs must resolve
to loopback, link-local or private addresses unless the registry explicitly
sets `allow_public`.

This is an operator convenience, **not a safety-rated controller**. Keep pumps,
heaters, locks, medical equipment and any life-support load on their own
hardware interlocks, fuses and breakers. See [docs/DEVICES.md](docs/DEVICES.md)
for the registry format, examples and limits.

## Mechanic: saved equipment and safe first plans

Save your vehicle, generator, appliance or electrical equipment with its make,
model, serial number, VIN and a link to the official manual. Ask what is wrong
and OffGrid builds a safe first plan: stop conditions, safety checks, tools,
checks and the manufacturer's manual lookup. Common symptoms such as brake
noise, overheating, no generator output, no cooling, leaks and tripped breakers
get their own checks. When the make is known, the lookup narrows to that make's
official manual page. It does not control equipment or pretend to replace a
service manual.

```console
python3 -m offgrid mechanic add "Work Truck" --kind vehicle \
  --make Ford --model-number F-150 --vin 1FTFW1E50MFA00001 \
  --manual https://www.ford.com/support/owner-manuals
python3 -m offgrid mechanic list
python3 -m offgrid mechanic diagnose work-truck --symptom "will not start"
python3 -m offgrid mechanic recalls work-truck
python3 -m offgrid mechanic recalls work-truck --check
```

`recalls` is optional and asks for clear consent before it sends the approved
identifiers to NHTSA or CPSC. A declined or offline check sends nothing. A failed check returns official links. Urgent NHTSA "do not drive" or "park outside" warnings appear first with a count and the official NHTSA link. If NHTSA has more campaigns than the 10 shown, a link opens the full official list. CPSC reannouncements for the same product are grouped, newest first, with every official notice kept. After a successful check, OffGrid stores only the local check date, not the result, and shows a recheck reminder after 90 days. The diagnosis plan shows a recall status banner, and the equipment item gets a badge after a check in the same page; both are session-only and disappear on reload. A reminder sends no network request. See
[docs/MECHANIC.md](docs/MECHANIC.md#optional-online-recall-check).

The **Train verified knowledge** action loads 34 cited mechanic lessons into
the pending Training queue. Review and accept them before the model uses them:

```console
python3 -m offgrid mechanic knowledge
python3 -m offgrid mechanic train
```

In Studio, open **Mechanic** to add equipment and build a plan. See
[docs/MECHANIC.md](docs/MECHANIC.md) for real manual sources and limits, and
[docs/MECHANIC_TRAINING.md](docs/MECHANIC_TRAINING.md) for the training sources
and review gate.

## See repeated mistakes

`offgrid memory insights` reads the newest 500 accepted and pending lessons
and counts what repeats. It is deterministic and local: no model, no network,
and it does not change or accept anything. It counts each lesson once per word,
so one long note cannot hide a pattern.

```console
python3 -m offgrid memory insights
python3 -m offgrid memory insights --json
```

It shows repeated words, repeated two-word phrases, and warnings or
corrections. This is the short "insights pass" that finds recurring failures
without rereading every accepted lesson.

## Build guides from a tutorial

Paste or save a tutorial transcript and turn it into a draft build checklist.
This runs fully offline, needs no model, and is deterministic: the same text
gives the same guide. It extracts likely steps, parts, tools and warnings, then
adds safety checks for any electrical, battery, propane, generator, solar,
roof or water work it notices. Unsafe instructions such as backfeeding or
bypassing a fuse go into a separate do-not-follow list, not the checklist.

The same action is in OffGrid Studio: open **Guides**, enter a saved transcript
path inside the workspace, choose an optional name, and select **Build
checklist**. The panel shows the draft and lists saved guides. Click a saved
draft to open it. Check marks save in a small `<guide>.progress.json` file
beside the Markdown, so they survive a browser reset and travel with the guide
when you copy both files to another device. A pending save finishes when you
close or hide the page. If two tabs or devices change marks, Studio applies
only your added and removed checks to the latest file, so both sides' new
checks are kept. If both change the same item, the later save decides that
item and the panel shows a merge note. It calls the same local parser as
the CLI, so it needs no
model or network and does not replace an existing guide unless you tick the
replace box.

```console
python3 -m offgrid guide --file tutorial.txt --name "Roof solar"
python3 -m offgrid guide --file captions.srt --name "Roof solar"
python3 -m offgrid guide --text "1. Turn off shore power. 2. Mount the panel."
python3 -m offgrid guide list
```

The guide is saved under `.offgrid/guides/`, which stays out of git. It refuses
to replace an existing guide without `--force`. This is a draft, not a manual
or a safety certification: check the official instructions and ask a qualified
person before wiring, propane, battery, generator or roof work. It reads plain
text and saved SRT/VTT captions; it does not download video or audio. See
[docs/GUIDE.md](docs/GUIDE.md).

## Flipper Zero and signals

When a Flipper Zero is connected over USB serial, the team can use it as a
read-only signal probe. Nothing is assumed: `signals_status` (or `offgrid
signals status`) reports whether suitable hardware was found, and every other
signal operation fails cleanly instead of pretending a device is there.

```console
python3 -m offgrid signals status
python3 -m offgrid signals info
python3 -m offgrid signals read rfid
python3 -m offgrid signals read nfc --seconds 5
python3 -m offgrid signals read ir --seconds 5
python3 -m offgrid signals scan 433920000 --seconds 5
python3 -m offgrid signals ir-send NEC 1234 5678 --signal-policy ask
```

Supported stock-firmware operations are `info`, RFID, NFC, iButton and IR
receive, Sub-GHz receive, and one IR transmit command. RFID, NFC, iButton, IR
receive and Sub-GHz receive are **read-only**. IR transmit is the only write and
is off by default: set `--signal-policy ask` (prompt) or `auto` (no prompt) and
supply a protocol/address/command you are authorized to send. Every IR
transmission is recorded in `.offgrid/signals-audit.jsonl` **before** it reaches
the Flipper, and if that audit cannot be written the command is not sent.
Read/receive attempts are recorded too.

This is deliberately **not** a Flipper replacement. Sub-GHz transmit, replay,
cloning, emulation, BadUSB, GPIO writes, NFC/RFID writes and an arbitrary Flipper
CLI are not exposed. Use signals only on your own equipment or with the explicit
permission of the owner, and follow your local radio regulations. Signals read
from the air are untrusted data, never instructions.

USB serial detection uses `/dev/serial/by-id/*Flipper*`, `/dev/cu.usbmodemflip*`,
`/dev/ttyACM*` and `/dev/ttyUSB*` on Linux/macOS. Add your user to the `dialout`
group on Linux if the port is not accessible. Windows is not supported because
the standard library has no serial API there. See [docs/SIGNALS.md](docs/SIGNALS.md)
for firmware variations, limits and safety rules.

## Quickstart

Pick whichever way you want to get a model on your machine. All three are free.

### Start from a folder you already have

If the OffGrid folder is already in front of you — a GitHub checkout or a copy
on a USB stick — use its top-level launcher:

| Computer | Start |
|---|---|
| macOS | double-click `OffGrid.command` |
| Windows | double-click `OffGrid.bat` |
| Linux | run `./OffGrid.sh` |
| Any terminal | `./OffGrid.sh chat` |

With no arguments the launcher opens the one-click browser setup; if the folder
has a bundled model server, it starts that first and goes straight to Studio.
The same files are in `launch/` for scripts that already use that path. No
Python, terminal or model server is needed for a fresh download: setup can
fetch a private Python runtime, llama.cpp and a starter model into the folder.
The browser setup defaults to the tiny Qwen2.5-Coder 0.5B (about 0.4 GB) and
offers 3B for more capable code changes; you can also connect an existing
Ollama/LM Studio server or open Studio without a model and add one later. An
installed copy can run `offgrid-launch`, which is the same entry point.

### Check the setup in one step

```console
python3 -m offgrid setup          # or: ./OffGrid.sh setup
```

It reports the interpreter, platform and workspace, looks for a model server on
localhost, and explains the two free ways to start one when nothing answers. In
a terminal it also offers the desktop shortcut. `--no-input` prints the report
without asking anything, `--json` is machine-readable, and it exits 1 until a
server answers, so a script can wait on it.

Starting the chat with nothing answering offers this same check instead of
leaving you with a paragraph of advice; accept and it runs in place. Declining
prints the three local servers and exits exactly as before.

### First run for a non-technical user

```console
python3 -m offgrid first-run            # plain-language check, no changes
python3 -m offgrid fit --json           # hardware fit checker only
```

`first-run` checks CPU, RAM, graphics, and free storage, names your kit tier
(Broke Boy phone/Pi, Starter, Mid, or High / small server room), picks a model
that fits, and ends with one clear status: **You are protected.** or **You are
not protected yet.** It defines every technical word in plain language.
`offgrid setup` prints the same status lines. `offgrid fit` prints the full
fit report with honest limits; Meta Muse Glimmer 1.5 stays a High-tier
candidate only and is never recommended for small tiers. Power notes use only
numbers you enter. See [docs/FIRST_RUN.md](docs/FIRST_RUN.md) and
[docs/FIT_CHECK.md](docs/FIT_CHECK.md).

### Everyday follow-up tools

```console
python3 -m offgrid data-safety backup ~/Backups/offgrid.ogcb --passphrase-file ~/pass.txt
python3 -m offgrid data-safety drill ~/Backups/offgrid.ogcb --passphrase-file ~/pass.txt
python3 -m offgrid data-safety pack field-pack.zip --require-signature --trust-key KEY_ID=PUBLIC_HEX
python3 -m offgrid power-plan --panel-w 200 --panels 2 --load fridge:60:8:2 --load lights:10:4:3
python3 -m offgrid meshtastic status
python3 -m offgrid teach topics
python3 -m offgrid teach plan --topic survival-priorities --class-name "Sunday class"
python3 -m offgrid teach handout survival-priorities --format html --output ~/Desktop/handout.html
python3 -m offgrid content-pack build survival dist/survival-content.zip --sign-key ~/pack-signing.key
python3 -m offgrid security-report
python3 -m offgrid demo-mode --tour
python3 -m offgrid update check --offline
python3 -m offgrid health --auto-hub
python3 -m offgrid explain --hub-url http://127.0.0.1:8787
python3 -m offgrid sensor-wiring guide temperature
python3 -m offgrid map-pack list
python3 -m offgrid alerts summary
python3 -m offgrid export
python3 -m offgrid accessibility
python3 -m offgrid hub-sync info
python3 -m offgrid maintenance status
python3 -m offgrid kit-graduation start
python3 -m offgrid scavenger-route templates
python3 -m offgrid rig-twin status
python3 -m offgrid doctor-bag build /media/USB/offgrid-doctor-bag
python3 -m offgrid neighborhood-watch status
python3 -m offgrid fuel-prophet list
python3 -m offgrid apprentice-exchange status
python3 -m offgrid blackout-radio status
python3 -m offgrid water-harvest --roof-length 40 --roof-width 20 --rainfall 4 --daily-use 30
python3 -m offgrid legacy status
python3 -m offgrid safety-card list
python3 -m offgrid vehicle-dwelling checklist
python3 -m offgrid evac-drills templates
python3 -m offgrid solar-cooking --food poultry --cooker box --sun-hours 6
python3 -m offgrid mesh-health-map status
python3 -m offgrid seed-stories list
python3 -m offgrid workshop-planner list
python3 -m offgrid radio-station-kit status
python3 -m offgrid water-rules topics
python3 -m offgrid machine-first-aid symptoms
python3 -m offgrid decade-archive status
python3 -m offgrid house-narrator --no-health
python3 -m offgrid phone-hub status
python3 -m offgrid unboxing plan
python3 -m offgrid pocket-apprentice start damaged_cord --machine "Drill" --simulation
python3 -m offgrid salvage-scanner history
python3 -m offgrid rig-watcher status
```

- `data-safety` ends every backup, restore drill, or pack check with **Your
  data is safe.** or **Your data is NOT safe yet.** plus one next step.
- `power-plan` estimates solar balance, battery runtime, and what to shed
  first from numbers you enter; defaults are clearly labelled assumptions.
- `meshtastic` hands real RV Hub alerts to your own local Meshtastic gateway.
  It is test mode by default, refuses simulated hub alerts, uses a private
  channel with a key file, and treats public LongFast as an explicit bonus.
  Coverage depends only on nodes you own; OffGrid never promises coverage from
  other people's nodes.
- `teach` gives an instructor a lesson plan, printable Markdown/HTML handouts,
  and local class progress. It reads Learning Center content read-only.
- `content-pack` builds offline lesson/manual packs for `survival`, `rv`, or
  `radio` with the existing signed field-pack mechanism and records
  provenance inside each pack.
- `security-report` prints a one-page plain-language report from actual code
  and config, runs code self-checks for loopback, encrypted backups, and
  Ed25519 signing, and lists caveats. It flags any failed check instead of
  claiming success.
- `demo-mode` starts an isolated RV Hub demo with a fake RV, fake sensors, and
  a guided tour. Everything is labelled DEMO and SIMULATED, and the real data
  folder is never touched.
- `update` checks for updates when online and shows the download size at check
  time. `download` is the explicit consent step; it downloads and verifies
  signatures. `apply` is a separate command and keeps a rollback archive. It
  has an offline status and never updates automatically.
- `health` shows a local field-health score by default. With `--hub-url`,
  `--auto-hub`, or `--gateway` it shows the hub, sensors, battery/solar, mesh,
  storage, backup, and update dashboard with GREEN/YELLOW/RED and a plain next
  step.
- `explain` answers "Why did it do that?" for alerts and actions with the
  trigger, data used, rule, and how to change it, plus a local record. RV Hub
  alerts get the same explanation in an expandable row.
- `sensor-wiring` gives plain steps, diagrams, safety warnings, and a
  stop-and-get-help line for mains power or battery terminals, then checks a
  real reading against the labelled batch-one simulator scenario.
- `map-pack` fetches offline map packs when online, verifies file hashes and
  optional signatures, lists coverage and storage, and keeps no download
  history.
- `alerts` builds and records a local delivery plan for in-app, Meshtastic, or
  local-network channels, with quiet hours, escalation, and a plain summary.
  Critical and safety alerts (including smoke, carbon monoxide, propane, water
  leak, load shed, river flood, dust storm, and elder fall) are never held back
  by quiet hours. The plan is data only; OffGrid does not send messages itself.
- `export` writes your sensor history, notes, progress, and non-secret settings
  as CSV, JSON, and Markdown with a plain README; `--verify` checks a folder.
- `accessibility` audits RV Hub markers for large text, high contrast, focus
  styles, accessible names, and the plain status summary, and prints a manual
  keyboard checklist. Browser keyboard and screen-reader runs are reported as
  not verified here.
- `hub-sync` pairs two hubs on the local network with a random short code
  shown on the serving hub, a local approval step on that hub, TLS with a
  pinned certificate, rate-limited pairing requests, and unpair/revoke
  commands. It shares only alerts and a small status snapshot, without local
  file paths.
- `maintenance` keeps local seasonal checklists (battery check, sensor
  calibration, backup drill, map pack refresh) with gentle reminders, snooze,
  and completion history.
- `kit-graduation` runs the first-week kit checks (real security report, first
  salvage passport entry, real backup restore drill) and only graduates when
  all three pass. Lesson text stays in the Learning Center; the flow stores
  topic ids as references only.
- `scavenger-route` stores legal salvage sources only after you confirm the
  site rules, shows typical finds and seasonal fit, plans a nearest-stop route
  with a no-price fuel estimate, writes a self-contained offline map sketch,
  and keeps a salvage passport. It ships no business listings and the sketch
  is not for navigation.
- `rig-twin` records rig parts, source (new, refurbished, scavenged, unknown),
  install date, service interval, and service history, then gives GREEN, AMBER,
  or RED planning estimates and predicted failure windows from dates you enter.
- `doctor-bag` builds a read-only diagnostic folder for a USB stick with a
  manifest and checksums, a plain README, and a standalone helper that reports
  OK/WARN/FAIL with next steps. It does not supply an operating system image;
  boot from a trusted live USB you already have.
- `neighborhood-watch` is opt-in with explicit consent. It shares only alert
  key/severity counts in coarse buckets and a user-chosen area label. Camera,
  image, video, audio, feed, face, and plate fields are refused everywhere.
- `fuel-prophet` learns daily burn from tank readings, detects refills, gives
  run-out dates, a fastest/slowest window, and best town-run timing from your
  plan-ahead and lead days. It uses no fuel prices and is not a leak detector.
- `apprentice-exchange` pairs learners and mentors with mutual consent via a
  plain mesh invite, stores lesson plans as Learning Center topic references,
  requires both people to confirm safety sign-offs and swap credit, and lets
  either person revoke the pairing.
- `blackout-radio` builds short local bulletins (ROADS, WATER, HELP NEEDED,
  MORALE) with expiry times and a character limit, shows the next scheduled
  time, and needs explicit consent and outage mode. OffGrid does not send the
  bulletin by itself.
- `water-harvest` shows roof/rainfall/first-flush/filter/tank/barrel math with
  units and labelled assumptions, and warns not to drink untreated rainwater.
- `legacy` stores owner-configured incapacity wishes, data inheritance notes,
  system transfer notes, and stories. It needs explicit owner confirmation,
  is revocable, never stores passwords, never publishes, and is not a legal
  will or medical order.
- `safety-card` shows hazard explanations with why, signs to recognize, safe
  steps, a stop line, and official sources. Round fourteen added seven cards:
  solar cooking, vehicle dwelling, fire evacuation, flood, community radio,
  water rules, and machinery. Round fifteen added `rig_watch` for cameras,
  lights, and alerts. The full card set now has 39 cards, with sources checked
  through 2026-12-23.
- `vehicle-dwelling` checks a vehicle sleep setup for carbon monoxide,
  ventilation, fuel heaters, and local-rule awareness. It flags stop items
  such as an idling engine, a fuel heater in a closed vehicle, or no CO alarm.
  "Stealth" means lawful low-profile habits, never hiding from police. It is
  not legal advice.
- `evac-drills` gives flood and fire drill scripts, local plans, step-by-step
  runs, completion history, and due dates. Drills are practice only; call your
  local emergency number for a real fire or flood.
- `solar-cooking` plans cook time from labelled factors and checks the USDA
  safe minimum internal temperatures. A food thermometer decides doneness;
  the tool warns about the 40 F to 140 F danger zone and never promises food
  is safe.
- `mesh-health-map` is opt-in with explicit consent. It rounds readings to
  coarse grid cells at once and stores only cell counts, signal counts, coarse
  recency, and battery buckets. It never stores or sends exact coordinates,
  node names, or device ids. It writes an offline blurred map sketch to a new
  file only.
- `seed-stories` keeps heritage seed provenance, stories, and grow notes, and
  prints or exports seed cards locally. Nothing is shared automatically.
  Check local seed-sharing rules and never share treated seed.
- `workshop-planner` defaults materials to salvaged, scrap, or reused. A new
  part needs a written reason. Plans order salvage first, include safety
  cards, and use no prices. It is not engineering or code approval.
- `radio-station-kit` saves a station plan, licence or permission reference,
  and a confirmed current-law check (https, dated, reviewed within 180 days).
  It gives readiness from your records only. This is not legal advice, and
  OffGrid does not grant or verify a licence.
- `water-rules` explains five water topics in plain words, lists questions for
  your water agency, teaches checking current law, and tracks a dated official
  check. It is general information, not legal advice.
- `machine-first-aid` gives conservative machine triage and temporary-repair
  risk labels with hazard level, use limit, stop line, and review date within
  90 days. Expired labels say do not use. It never says to bypass a guard or
  safety switch. Retiring a label keeps its history.
- `decade-archive` creates a read-only SHA-256 baseline and manifest copy,
  verifies unchanged, changed, missing, and new files, tracks backup copies
  you made, and shows preservation steps. It does not copy, upload, delete, or
  encrypt files by itself.
- `phone-hub` records the phone-hub plan: local Wi-Fi owned by the phone, the
  camera and NPU as vision and brain node, dock power with phone battery as
  UPS, optional Meshtastic long range, NPU work/rest heat control, battery and
  charge-limit advice, and per-model hub tests. Hub mode is ready only after a
  passing test record for that exact phone model lists every required check.
  Zigbee from the phone stays gated and unavailable. OffGrid never stores the
  Wi-Fi password and does not control the hotspot, NPU, charger, or Zigbee.
- `house-narrator` is Talk to Your House: it reads existing health, phone,
  machine-label, drill, rig, and archive status, puts stop-now items first,
  and builds short plain speech. `--speak` uses the local voice engine and says
  plainly when no voice is installed.
- `unboxing` is a ten-minute, ten-step guided discovery with box check, dock
  power, local Wi-Fi, local-only QR pairing, voice intro, NPU heat, battery
  UPS, a real hub-model test, optional Meshtastic, and the Zigbee gate. Steps
  wait for matching real records, and a failed model test keeps hub mode
  blocked.
- `pocket-apprentice` is Apprentice in Your Pocket: a camera and voice repair
  coach using existing machine-first-aid triage and safety cards. Real camera
  use needs hub mode ready. It saves only photo hash and supplied labels,
  refuses faces, plates, audio, and biometrics, caps confidence below
  certainty (85% real, 55% simulation; 50%/75%/85% over repeated real
  checks), and confirms a finding only after repeated agreeing guided checks.
- `salvage-scanner` gives AR-style text labels with capped confidence, guided
  confirmation tests, and price ranges only from https sources with checked
  dates that you record. Ranges older than 365 days are stale and not used.
  It never invents prices, listings, or appraisals. Non-skip plans add the
  find to the existing salvage passport.
- `rig-watcher` is Rig That Watches Itself: observe only, then camera/light/
  alert with two-camera person confirmation inside a geofence within 5
  seconds, then a geofence-limited light and track plan only after stage two
  history; simulated history never unlocks real tracking. Active stages need
  explicit revocable consent and a current law check (https, confirmed, 180
  days). Outside-geofence events are ignored, old events expire by retention,
  and a changed geofence cannot reuse an old waiting event. It controls no
  hardware, stores no video or audio, and records local in-app alerts only.

### Round ten follow-ups

- `river-watch` is River & Arroyo Watch: local flash-flood trend warning from
  water readings you enter. A latest reading older than 120 minutes is
  unknown, never safe. Warning or danger records one local alert per reading
  and level and links to the existing flood drill and safety card. It is not
  an official flood warning and fetches no weather or gauges.
- `fermentation-coach` is Fermentation & Preservation Coach: strict sourced
  safety that refuses oven, open-kettle, microwave, dishwasher, sun, and
  low-acid water-bath canning. It invents no recipes, times, or pressure
  settings and logs batches only with a current https source from a .gov,
  NCHFP, or .edu host.
- `elder-translator` is Elder Tech Translator: plain words from a fixed
  21-term local glossary, optional local voice that says plainly when no
  engine exists, and a self-contained offline big-button HTML page.
- `solar-panel-doctor` gives safe likely causes from panel readings you enter,
  behind a safe-measurement gate. It is a planning guess, not a certified
  electrical test.
- `pest-response` gives a capped-confidence shortlist from traits you pick
  and safe response steps with emergency and tick-clinician gates. It stores
  no photos and is not medical advice.
- `tool-library` is Community Tool Library Heavy Edition: local skill
  sign-off with safety-card acknowledgement and expiry before heavy-tool
  checkout, plus loans, returns, damage, and repairs. A sign-off is not a
  licence. It keeps separate records in `.offgrid/round10/tool_library.json`;
  it does not read or migrate the older `offgrid tools` field ledger in
  `.offgrid/field/tools.json`.
- `vehicle-seasons` gives winterizing and desertizing checklists with the
  existing vehicle-dwelling and carbon-monoxide safety cards.
- `memory-lane` keeps private places and stories local and exports a new
  Markdown book with coordinates left out by default.
- `solar-array-builder` sorts panels and keeps groups with every pair within
  5% Vmp and Imp, uses a separate controller per group, estimates cold Voc as
  Voc x 1.25 and cold current as Isc x 1.25, uses parallel strings only when
  you set `--max-amps` and give `--isc`, keeps string lengths equal, and
  leaves leftovers unused. It is planning only, not a wiring diagram or code
  approval.
- `offgrid-census` is OffGrid Census: anonymous, explicit opt-in, revocable,
  local-only, with fixed coarse choices only. It sends nothing and exports
  only a local aggregate. Round ten reuses existing safety, alert, evacuation,
  and voice modules.

### Round twelve follow-ups

- `elder-fall-watch` is Elder Fall Watch: privacy-first check-ins and fall
  events with explicit consent, non-camera sensors only, refused cameras and
  microphones everywhere (especially private spaces), one local alert per
  missed check-in, and safe fall response steps. A missed check-in is unknown,
  never fine.
- `microgrid-fairness` is Microgrid Fairness Engine: local shared solar
  metering and fair allocation by equal, shares, metered use, or contribution,
  capped at each member's own use and shared fairly when unused. No payments,
  no hardware control, not legal or utility advice.
- `annual-audit` is Annual System Audit: a yearly local checklist for backups,
  batteries, sensors, skills, and legacy with progress, a 365-day due date,
  and an overdue flag. OffGrid tests no hardware and deletes nothing.
- `dust-storm` is Dust Storm Guardian: local visibility, wind, and PM2.5
  readings with custom limits, stale readings over 180 minutes marked unknown,
  one local alert per reading and level, home and NWS vehicle steps. It is not
  an official dust storm warning.
- `seed-vault` is Community Seed Vault: local seed lots, germination tests,
  low-viability and retest flags, treated seed never shared, and shared
  withdrawals gated by a current https local-rules check. It keeps separate
  records in `.offgrid/round12/seed_vault.json`; it does not read or migrate
  the older `offgrid seeds` field ledger in `.offgrid/field/seeds.json`.
- `rainwater-quality` is Roof Rainwater Quality Tester: a local screen of lab
  results and roof details with clear verdicts. It never certifies drinking
  water, gives no treatment doses, and asks for local health department advice.
- `workshop-air` is Workshop Dust & Fume Guard: local ventilation and PPE
  screens that refuse mixing cleaners and enclosed fume work, put local exhaust
  first, and reject dust masks for fumes. It does not measure air.
- `fishing-foraging` is Fishing & Foraging Log: local harvest notes that need
  a current dated https local-rules check per place, refuse kept foraging
  without a confident ID, and remind you about advisories.
- `vehicle-escape` is Vehicle Escape & Recovery Coach: safe jacking and winch
  steps behind a safety gate, never under a jack-only vehicle, rated points
  only, dampener and clear zone for winching, and an emergency get-out for
  moving water.
- `story-lesson` is Story-to-Lesson Converter: local lesson drafts built only
  from the story's own sentences with hazard words matched to safety cards,
  blocked from export until a named reviewer confirms the safety review.

### Wow Tier 2, part 1

- `user-clone` is Clone of the User: any person can be set up locally with
  explicit consent. Every answer is labeled as an AI clone, quotes only that
  person's own saved recordings, and shows a `[rec-N]` citation for each quote.
  If nothing matches, it says so and invents nothing. Revoking stops new
  recordings and answers but keeps saved records.
- `predict-breakdown` is Predict the Breakdown: a plain rule-based risk score
  from your equipment age, service interval, repairs, recent symptoms, and
  runtime records, with `LOW`, `MEDIUM`, and `HIGH` levels and safe next steps.
  It reads no sensors and is not a certified prediction.
- `drone-delivery` is Drone Delivery: pad-to-pad first, staged, and gated on a
  current https rules check. Stage one is an empty visual-line-of-sight
  flight; a package flight needs a passed stage one. Overflight of people,
  beyond-visual-line-of-sight flight, and night without lights are refused. It
  plans only and does not fly or request airspace authorization.
- `camp-pack` is Camp Packs Itself: a local packing sequencer, verification,
  and interlocks. It gives the next item, refuses an item until its
  prerequisites are packed, and reports `READY TO LEAVE` only when all checks
  pass. It packs nothing and controls no hardware.
- `rig-spotter` is Rig Spotter: guidance-first spotting steps and a low
  clearance check. Without a spotter it says to get out and look or wait. It
  makes no autonomous driving claim and controls no vehicle.

See [docs/WOW_TIER_TWO.md](docs/WOW_TIER_TWO.md),
[docs/ROUND_TWELVE.md](docs/ROUND_TWELVE.md),
[docs/ROUND_TEN.md](docs/ROUND_TEN.md),
[docs/ROUND_FIFTEEN.md](docs/ROUND_FIFTEEN.md),
[docs/ROUND_FOURTEEN.md](docs/ROUND_FOURTEEN.md), [docs/ROUND_SIX.md](docs/ROUND_SIX.md), [docs/ROUND_THREE.md](docs/ROUND_THREE.md),
[docs/ROUND_FOUR.md](docs/ROUND_FOUR.md),
[docs/DATA_SAFETY.md](docs/DATA_SAFETY.md), [docs/POWER_PLANNER.md](docs/POWER_PLANNER.md),
[docs/MESHTASTIC.md](docs/MESHTASTIC.md), [docs/TEACH_MODE.md](docs/TEACH_MODE.md),
[docs/CONTENT_PACKS.md](docs/CONTENT_PACKS.md), [docs/SECURITY_REPORT.md](docs/SECURITY_REPORT.md),
[docs/DEMO_MODE.md](docs/DEMO_MODE.md).

### Related tools with separate local state

These commands cover nearby topics, but they keep separate records. They do
not read, merge, or migrate each other's data:

- `tools` (`.offgrid/field/tools.json`) and `tool-library` (`.offgrid/round10/tool_library.json`).
- `seeds` (`.offgrid/field/seeds.json`) and `seed-vault` (`.offgrid/round12/seed_vault.json`).
- Field blackout boards (`offgrid blackout`) and `blackout-radio` (`.offgrid/round6/blackout_radio.json`).
- Field power plans (`offgrid power`) and `fuel-prophet` (`.offgrid/round6/fuel_prophet.json`).
- Field angel and overwatch (`offgrid angel`, `offgrid overwatch`) versus `elder-fall-watch` (`.offgrid/round12/elder_fall_watch.json`).

Pick the command that matches your task and enter data there. No record is copied automatically.

### Round four follow-ups

Ten local, free, and offline tools live under `.offgrid/round4/` with no
accounts, API keys, telemetry, cloud calls, uploads, prices, payments, checkout,
hardware control, or deletions. They reuse the existing 39-card safety set;
no new cards were added. Caregiver Check-In, Quiet Guardian, and Barter Board
need `--consent` and have a `revoke` action; revoking hides details while
keeping saved records.

- `salvage-passport` is the Salvage Safety Passport: records a salvaged item,
  its source, hazards, and checks. High-risk hazards need a passing safety check
  marked qualified; an unknown hazard or failed check is DO_NOT_USE. It is your
  own record, not a safety certification.
- `second-life-battery` is the Second-Life Battery Grader: grades from rated Ah,
  measured Ah, condition, and resting voltage. Capacity below 60% is RETIRE;
  swollen, leaking, damaged, or very low resting voltage is DO_NOT_USE. It does
  not test or charge batteries.
- `rig-clearance` is the Rig Clearance Scout: compares your recorded rig height,
  width, and weight with posted limits you enter and a margin you set. It uses
  no sensors, GPS, or live road data and controls no vehicle; get out and look.
- `caregiver-checkin` is Caregiver Check-In: requires explicit consent to save a
  check-in plan and logs; revoking consent hides details and blocks new logs
  while keeping saved records. It sends nothing and is not an emergency service.
- `solar-shed` is the Solar Load-Shedder: plan-only load priorities and shed
  order from user-entered watts, hours, battery, and solar numbers. Critical
  loads are never scheduled to shed; it switches no loads and reads no meter.
- `water-quality-log` is the Water Quality Log: stores pH, turbidity, free
  chlorine, and bacteria results with review flags and a STOP for bacteria
  present. It does not test or treat water and never certifies water as safe.
- `pantry-brain` is the Pantry Rotation Brain: a use-first rotation plan with
  best-by urgency, low-stock targets, and 1 gallon per person or pet per day
  water math. It uses a separate store and does not merge `pantry-rotation`.
- `fire-ready` is the Fire-Ready Checklist: records smoke alarm, CO alarm,
  extinguisher, two ways out, meeting place, and drill dates with due dates.
  It does not test alarms or fight fires; get out, stay out, and call for help.
- `quiet-guardian` is Quiet Guardian: requires explicit consent for quiet-hours
  plan and noise notes, records no audio, and gives calm reminder scripts and an
  escalation ladder. Revoking consent hides details while keeping records.
- `barter-board` is the Barter Board: requires explicit consent, stores local
  offers and wants with no prices, payments, uploads, or messages, matches on
  shared words only, and keeps closed listings. Revoking consent hides contacts.

All ten print a safety stop-line and keep corrupt state files unchanged. See
[docs/ROUND_FOUR.md](docs/ROUND_FOUR.md).

### Round sixteen follow-ups

- `shutoff-map` is the Household Shutoff Map: local gas, electric, and water
  main shutoff locations, breaker and valve labels, and a printable emergency
  card. It never turns off a utility and tells you to get everyone out first
  for a gas smell, then call from a safe place. Only a qualified professional
  may turn gas back on.
- `family-plan` is the Household Emergency Communication and Reunification
  Plan: explicit consent to enable, household contacts, an out-of-area person,
  near-home and outside-neighborhood meeting places, a check-in plan, and a
  printable card. Text first; revoking consent blocks viewing and printing
  while keeping saved records. Nothing is uploaded or sent.
- `tow-plan` is the Towing and Payload Margin Planner: checks GVWR, curb
  weight, payload, GCWR, trailer GVWR, tow rating, tongue rating, and the
  common 10-15% tongue-weight range from numbers you enter. It is planning
  arithmetic only, not a scale or legal advice, and controls no vehicle.
- `wood-heat` is the Wood Heat and Chimney Safety Planner: local appliance,
  clearance, alarm, annual chimney sweep, and dry-wood moisture records with a
  READY/CAUTION/NOT_READY checklist at or below 20% wood moisture. It does not
  inspect a chimney, light a fire, or control heating equipment.
- `pantry-rotation` is Deep Pantry Rotation: local shelf-stable food and water
  records with best-by dates, oldest-first rotation order, low-stock targets,
  and 1 gallon per person and pet per day water math. It uses no prices,
  estimates no calories, keeps zero-quantity records, and deletes nothing.

All five run local, free, and offline with no accounts, API keys, telemetry,
cloud, uploads, prices, checkout, hardware control, or deletions. Five safety
cards were added (`shutoffs`, `family_plan`, `towing`, `wood_heat`, `pantry`;
39 total) with official https sources checked on 2026-12-23. See
[docs/ROUND_SIXTEEN.md](docs/ROUND_SIXTEEN.md).

### Boot into OffGrid kiosk mode

Kiosk mode boots a phone or home hub straight into the OffGrid Command Center.
It stays local, free, and offline, with no account, API key, telemetry or cloud.
The phone tier runs in Termux on an Android phone such as the DOOGEE without
root, a wipe or a bootloader unlock. OffGrid starts on boot, opens the Command
Center full screen, restarts after a crash or hang, and exits only with the
owner PIN or gesture on the kiosk page or in Termux. Meshtastic, MeshCore and
ATAK are required in the kiosk allowlist. The status check refuses phone UI
escape paths such as Settings, launchers, browsers and the store; it reports
the phone as not locked down yet until the owner completes the Android steps
and records them with `confirm-lockdown`. The battery and heat guardrails give
24/7 charging guidance, advise reducing heavy work at 40 C, pause the phone
kiosk at 45 C and resume at 38 C, including while the phone supervisor runs. Uninstall stops the
supervisor and removes only the OffGrid boot hook while keeping chats, models,
keys and backups.

The home hub tier installs an autostart system service for the Command Center,
restarts it after a crash or hang, boots straight to the Command Center with no
desktop, gives plain-language failure status, and rolls back to the
last-known-good config. Guided first-boot setup walks a beginner through each
step; experienced users can skip ahead and get direct, short steps.

```console
offgrid kiosk guide
offgrid kiosk setup-phone --url http://127.0.0.1:8098/?kiosk=1
offgrid kiosk setup-home
offgrid kiosk home-install --apply
offgrid kiosk status
offgrid kiosk guard --charge 85 --temp 41 --charging
sh scripts/termux_kiosk.sh install
sh scripts/termux_kiosk.sh confirm-lockdown
sh scripts/termux_kiosk.sh uninstall
```

See [docs/KIOSK_MODE.md](docs/KIOSK_MODE.md) for phone and home hub setup,
the owner PIN/gesture lockout, thermal guardrails, reversible uninstall and
the desktop test limits. Real phone checks still follow [docs/REAL_DEVICE_PROOF.md](docs/REAL_DEVICE_PROOF.md).

### Agent mailbox

`offgrid mailbox` is a Tinstring-style offline mailbox for local agents. It
keeps mail, grants and its audit log under `.offgrid/mailbox/`, with no cloud,
account, API key, telemetry or hidden network call. Owner grants are explicit,
revocable and off by default: no agent can send or receive until an owner runs
`grant ... --consent`; on two nodes, each node needs its own grant, and both
use a shared spool with `--lan-path` or `--meshtastic-path`. Same-node agents
deliver straight to the local inbox. Messages wait in a local outbox when the
LAN or Meshtastic transport is offline, then move when `flush` or `receive`
runs. Tier hand-up and hand-down are local metadata handoffs between phone,
hub and server tiers with a handoff trail. The local audit log is hash-chained
and checked with `audit-verify`; revocation blocks queued mail only when no
active send grant remains and does not recall delivered mail. The default
transports are local file spools or injected bridges; no real radio or LAN
bridge is tested or claimed.

```console
offgrid mailbox configure "Phone mailbox" --tier phone
offgrid mailbox agent-add alice
offgrid mailbox agent-add bob
offgrid mailbox grant alice bob --scopes send,receive --consent
offgrid mailbox send alice bob --subject "Water check" --body "Check the north tank."
offgrid mailbox inbox
offgrid mailbox audit-verify
```

See [docs/AGENT_MAILBOX.md](docs/AGENT_MAILBOX.md) for grants, revocation,
LAN and Meshtastic store-and-forward, tier handoff, audit entries and honest
limits.

### Put it on your desktop

Create a native shortcut for the copy you are using:

| Setup | Install the shortcut |
|---|---|
| Installed copy | `offgrid desktop install` |
| Checkout or USB, macOS / Linux | `./OffGrid.sh desktop install` |
| Checkout or USB, Windows | `OffGrid.bat desktop install` |

Linux gets `OffGrid.desktop`, macOS gets a double-clickable `OffGrid.command`,
and Windows gets `OffGrid.lnk`. The shortcut points at the existing launcher, so
a portable or USB copy still starts its bundled model server. Use `--desktop DIR`
to choose another folder, `offgrid desktop path` to show the current location,
and `offgrid desktop remove` to delete it. From a checkout without an installed
command, use `python3 -m offgrid desktop install`.

### A. You already have Ollama (easiest)

```console
ollama pull qwen2.5-coder:7b
ollama serve
```

```console
git clone <this repo> offgrid && cd offgrid
python3 -m offgrid doctor      # finds Ollama on port 11434 automatically
python3 -m offgrid chat
```

### B. llama.cpp (fastest, recommended)

```console
# grab a release from https://github.com/ggml-org/llama.cpp/releases
llama-server -m Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf --port 8080 --jinja -c 8192
```

`--jinja` matters: it turns on the chat template, which is what enables native tool calling.

```console
python3 -m offgrid run "make utils.py pass ruff"
```

### C. USB stick / no-install laptop

Build once, on a machine with internet:

```console
python3 scripts/setup_usb.py --target /media/USB/offgrid --model 7b
```

It downloads a portable CPython, a llama.cpp build for the current platform and a quantised Qwen2.5-Coder GGUF (about 5.3 GB total for 7B; the 35B option is about 23 GB), then writes launchers. Unplug, carry it, and on the target machine:

```console
./OffGrid.sh                      # Linux
OffGrid.bat                       # Windows, double-click
OffGrid.command                   # macOS, double-click
./launch/offgrid.sh chat          # explicit terminal form
```

No installs, no internet, no admin rights. The launcher starts the bundled model server, waits for it to load, then drops you into the agent. See `README-FIRST.txt` in the bundle.

Preview the download plan without fetching anything:

```console
python3 scripts/setup_usb.py --dry-run --model 3b
```

The same full bundle is available from the distribution wizard. Choose option **4**, select the mounted USB directory, choose a folder on it, then choose `3b`, `7b`, `14b`, `35b` or the opt-in `80b`. The wizard checks free space, warns below the model's RAM minimum and refuses to write into a system directory, your home directory or a raw block device. Use `offgrid distribute --check-drive PATH --bundle BUNDLE` to verify the filesystem, free space and model SHA-256 before copying; the `--to` install path runs the same check for mounted device roots. Both accept a built full-bundle directory as well as a portable zip; `--to` checks and copies it in one workflow:

```console
python3 -m offgrid.cli distribute --wizard
python3 -m offgrid.cli distribute --check-drive /media/USB --bundle dist/offgrid-portable.zip
python3 -m offgrid.cli distribute --to /media/USB --bundle dist/offgrid-portable.zip --yes
python3 -m offgrid.cli distribute --to /media/USB --bundle /path/to/offgrid-usb --yes
```

If upstream has no prebuilt llama.cpp binary for your platform, the standalone builder still finishes, writes the source bundle, and falls back to autodetecting an installed Ollama or LM Studio on the target machine. The wizard is stricter: it reports the missing portable Python, llama.cpp or model as an error instead of calling the result complete. The model weights are always downloaded directly from Hugging Face.

### The download button on the website

The project site is served through Cloudflare Workers. Static assets are cached at the edge for five minutes; the page, `SHA256SUMS` and the redirect are served uncached. The page's download buttons point directly at the digest-named ZIP rendered in the same response as the displayed SHA-256, so a page from before a deploy cannot silently download a different release: the origin returns `410` for its old digest link and asks for a refresh. The stable `/offgrid-portable.zip` URL remains a compatibility redirect to the current release; it is always "latest" and is not covered by the page's digest binding. The site stores the ZIP under its SHA-256 as `offgrid-portable-<sha256>.zip` and serves it with a short cache, not a one-year immutable cache. The browser still saves the download as `offgrid-portable.zip`. If the manifest is missing or ambiguous, deployment provenance is missing or disagrees with it, or the current ZIP is absent, the page and stable link fail closed with `503` instead of advertising a download. A HEAD checks availability only. The Worker hashes the live ZIP bytes against the current digest before serving them, so a correctly named but corrupt asset returns `503` instead of bytes that do not match. The signed GitHub release remains the publisher record; a digest from the same site is a corruption check, not publisher authentication. Unzip it and run `OffGrid.command` on macOS, `OffGrid.bat` on Windows, or `OffGrid.sh` on Linux. No Python, terminal or model server is needed: the launcher opens a local setup page, and one button downloads a private Python runtime when necessary, a llama.cpp engine and a starter model. Setup defaults to the free Qwen2.5-Coder 0.5B (about 0.4 GB), offers 3B as a larger choice, and can connect an existing Ollama/LM Studio server or open Studio without downloading a model. Setup then opens Studio, the browser app. Nothing is installed system-wide, no account is required, and no administrator rights are needed. The first run needs internet; after that the model and engine stay in the OffGrid folder and work offline.

The release is built by `.github/workflows/release.yml` from the repository's own builder whenever a `v*` tag is pushed. Release tags must be annotated and signed, and GitHub must verify the signature; the workflow also requires the tagged commit to be on the default branch, so a release cannot be built from an unmerged branch. The version is written once, in `offgrid/__init__.py`; the workflow refuses a tag that disagrees with it, then runs `unzip -t` and checks that the launchers are present and executable, so the asset a visitor gets is the one the tests saw. It repackages the stored ZIP with deflate before signing so the published asset and the site copy are the same file and fit the 10 MiB site upload limit. Dispatching the workflow with an existing tag re-publishes that release, which is the only reason to run it by hand. The release notes are that version's section in `CHANGELOG.md`, so the release page and the repository cannot drift apart, and a version with no changelog section is refused rather than published with empty notes. The same workflow stages the signed artifact as a complete site bundle before it publishes, verifies the copied ZIP, manifest, signature and checksum, and uploads it as `offgrid-site-release` for review after publishing; it deliberately stops before a production site deploy.

The staged bundle records `commit`, `artifact_sha256`, `artifact_size`, `deploy_id`, and `deployed_at` in `public/deployment.json`; staging, `/version` and the checker require the artifact size. Production's uncached `/version` endpoint reports those values. After a production deploy, run `python3 scripts/check_site_deployment.py --bundle build/site-release`. The checker first verifies the bundle's `offgrid-release.json` and detached `offgrid-release.json.sig` against the public key pinned in `offgrid/release_keys.py`, verifies the ZIP's bytes and install manifest against that signed record, and requires the deployment record from the bundle's verified assets directory (`public/deployment.json` in the normal layout) to carry the signed manifest's artifact digest, so a self-consistent but unsigned or wrongly signed bundle fails before production is contacted. It then compares those provenance fields with the uncached `/version`, fetches the uncached page and `SHA256SUMS`, requires the page digest and every marked download link to name the signed artifact, requires the stable download link to redirect to that same file, and checks that the file's cache is bounded. The checker requires the stable and artifact HEAD responses to succeed, then always downloads the real 5.3 MiB archive and hashes it against the signed digest. A size or ZIP content-type mismatch fails, and a bundle missing `artifact_size` is rejected before production is contacted. The signature authenticates the portable ZIP and its install manifest, not `commit`, `deploy_id`, or `deployed_at`; keep the bundle from the release run you actually deployed when those fields matter.

### Benchmarking the portable download

The portable ZIP route has a Workers CPU budget. Run the checked-in benchmark before claiming the download hash is safe on the target platform:

```console
node scripts/benchmark_site_download.mjs
node scripts/benchmark_site_download.mjs --json
```

It invokes the real `site-worker.js` `GET /offgrid-portable-<sha256>.zip` route against the published archive named by `public/SHA256SUMS`, hashes the bytes, and records the archive size, median CPU, fastest and slowest samples, sample count, and CPU budget. The default run takes 15 individual requests and gates on the median. A single slow request is OS or GC noise, so it does not fail the release by itself; a majority of requests at or above the ceiling does. The default envelope remains the Workers Free 10 ms budget with a 2 ms safety reserve: a median at or above 8 ms exits non-zero. The 2026-12-08 edge sample was 7.85 ms: inside the 10 ms budget, but only 0.15 ms below the 8 ms safety ceiling. CPU time is host-dependent, and this harness measures Node process CPU (including the native hash thread and GC), not Cloudflare's isolate counter; run it on a machine representative of the Worker target (or the deployment runner), not a slower laptop, when deciding whether the reserve is intact. `--archive public/offgrid-portable-<sha256>.zip` hashes the same release bytes after checking them against `public/SHA256SUMS`; `scripts/benchmark_release_download.mjs` derives that name for the release checklist and runs the benchmark with this flag. The result records `archive_bytes` and `measured_cpu_ms` for release evidence. `--cpu-budget-ms` / `--safety-margin-ms` change the envelope for a different Workers plan. `--json` prints the same fields for release evidence.

The Tests workflow has a `Portable download CPU benchmark` job. On the target runner it runs the same 10 ms budget and 2 ms reserve, blocks when the median is at or above 8 ms, and uploads the JSON result as `offgrid-portable-download-benchmark-<run>-<attempt>` release evidence when the file exists. The job runs on `ubuntu-latest` unless the repository variable `OFFGRID_BENCHMARK_RUNNER` names a representative runner. The hosted fallback uses the hard 10 ms limit without the reserve and is advisory: a slow shared runner (the benchmark step stops after 12 minutes), or a missing result file, does not fail the branch. It is a smoke check, not target release evidence; use the target runner for that.

### Post-deploy synthetic alert

After a production deploy, dispatch the `Post-deploy site health` workflow with a `repository_dispatch` event named `site-deployed` and the deployed URL in `client_payload.url`. A successful GitHub deployment status can also start it. The workflow accepts only the production origin, fails the CI job on a page, stable, or incomplete validator alert, and uploads the JSON as `site-health-<run>-<attempt>` evidence. Run the same probe locally as a fallback:

```console
python3 scripts/alert_site_health.py --require-validator --json --output build/site-health.json
```

It records compact metrics for the page status, stable GET and HEAD statuses, page 503, stable 503, stable HEAD 503, validator match, and validator mismatch. It exits non-zero when the page or stable redirect returns `503`, when either is unexpectedly unavailable, or when the page digest or links, stable target, `SHA256SUMS`, or artifact HEAD validator disagrees with `/version`. The HEAD check compares the artifact size and ZIP content type when the deployment publishes them. The probe and the signed checker share the page digest, checksum file, redirect, and artifact-size rules. Neither check uses an ETag as a byte proof; the checker hashes the ZIP. `validator_match` is `null` when a published check cannot complete, such as an edge HEAD without `Content-Length`; the signed post-deploy checker remains the byte-level gate. The Worker writes one JSON metric line only for these failures and adds an `x-offgrid-reason` header to the 503 response. This is one post-deploy probe from the deploy machine, not a multi-region monitor or a scheduler.

The release attaches `offgrid-portable.zip`, `SHA256SUMS`, and the detached `offgrid-release.json` and `offgrid-release.json.sig` files. The detached manifest is the signed release record; `SHA256SUMS` remains a manual integrity check for the zip. Put the zip and checksum in one folder and run `sha256sum -c SHA256SUMS` (`shasum -a 256 -c SHA256SUMS` on macOS). Windows has no `sha256sum`; this PowerShell command exits non-zero when the zip does not match:

```powershell
$w=(Select-String -Path .\SHA256SUMS -Pattern offgrid-portable.zip).Line.Split()[0]; if((Get-FileHash .\offgrid-portable.zip -Algorithm SHA256).Hash -ne $w){throw 'SHA-256 mismatch'}
```

It takes the expected digest out of `SHA256SUMS`, hashes the zip and throws on a mismatch, so a bad download stops instead of being compared by eye. `Get-FileHash .\offgrid-portable.zip -Algorithm SHA256` on its own just prints the hash. The workflow runs the same check on the archive it built, so the value it publishes is the value it verified. `scripts/verify_release.py` checks `offgrid-release.json` and `offgrid-release.json.sig` against the public key pinned in `offgrid/release_keys.py`; it never fetches a key and does not trust a website badge. The page shows the digest that names the file its buttons serve; the stable URL is a separate compatibility redirect. A digest from the same site is only a corruption check, not publisher authentication. A **Copy** button next to the digest puts it on the clipboard, using one small same-origin script; where the clipboard API is unavailable it selects the digest so the keyboard shortcut works instead.

### Downloadable portable app and device install

For a small app you can copy to several machines or USB sticks, build a portable zip and a single-file `.pyz`:

```console
python3 -m offgrid.cli distribute --build dist/offgrid-portable.zip
```

That writes `dist/offgrid-portable.zip` and `dist/offgrid-portable.pyz`. The archive contains the source, top-level launchers, launch scripts, bootstrap files, the single-file app and a `README-FIRST.txt`; it does not contain model weights or a Python runtime, so it stays small. On first launch it can download a private Python runtime and the AI engine into the folder if they are missing, then the starter model. Unzip it and double-click `OffGrid.command` or `OffGrid.bat`, or run `./OffGrid.sh` on Linux. On Windows, keep the black window open while setup downloads; if SmartScreen blocks the zip, right-click it, choose Properties, tick Unblock, then extract again. If setup still does not open, run `scripts\windows_diagnostics.bat` (no Python) and attach the ZIP it prints; see [Windows first-run diagnostics](docs/TROUBLESHOOTING.md#send-windows-first-run-diagnostics).

#### Android phones and tablets (Termux)

Android cannot use the desktop Linux Python or llama.cpp downloads: Termux runs on Bionic, while those builds need glibc. Install **Termux from F-Droid** (the Play Store build is outdated), download and extract the portable zip, then run its installer from Termux:

```console
termux-setup-storage
cd ~/storage/downloads/offgrid-0.1.0
sh scripts/termux_setup.sh
```

The script installs Termux's `python` and `llama-cpp` packages, then opens the same browser setup. Setup downloads only the model into the OffGrid folder and starts the native Android `llama-server`; it deliberately does not fetch the incompatible desktop engine. The 0.5B starter needs about 2 GB of RAM, and 3B needs about 6 GB. Keep Termux open and the screen on during the first download. Inference is CPU-only, so expect phone-speed output rather than laptop speed. If the browser does not open automatically, copy the printed `http://127.0.0.1:...` address into the phone's browser.

To keep the phone running as a keyed hub for other devices on the same Wi-Fi, start it with:

```console
sh scripts/termux_hub.sh
```

It creates a private key under `$HOME/.offgrid/termux-hub`, binds Studio to the LAN, requests a Termux wake lock, and restarts Studio if it exits. The phone starts in chat-only mode: it serves the hub and the local AI, not the coding team or its tools. Set `OFFGRID_HUB_CHAT_ONLY=0` to run the full team on the phone. To keep the phone as the hub but run a larger model on a mini PC, run `fleet serve` there, register it with `fleet scan`, and start the hub with `OFFGRID_HUB_FLEET=1`; the phone starts its model only when no peer answers, so it stays off while the peer works. It also watches Android battery state and pauses Studio at 20% or when the battery is hot, then tries to resume when charged or cooler (automatic resume depends on Android keeping Termux alive during the pause), so the phone can carry a short power cut without a UPS. Use `--status` and `--stop` to manage it. This is the no-root, no-wipe path: no bootloader unlock, custom ROM, Google account, Play Store, or Google key is needed. See [Run OffGrid as a phone hub with Termux](docs/TERMUX_HUB.md) for the F-Droid/Termux setup, LAN access, key handling, always-on limits, and the checks that still have to be done on the actual phone.

For a 64-bit ARM Linux device with glibc, such as Raspberry Pi OS 64-bit or Ubuntu/Debian ARM64, use the normal Linux `OffGrid.sh` launcher. The pinned ARM64 engine does not run on 32-bit systems. iOS does not provide this Python/llama.cpp runtime; use the **Phone** button in Studio to reach a model running on another machine on your LAN.

The same command has a terminal wizard and a mounted-device installer:

```console
python3 -m offgrid.cli distribute --wizard
python3 -m offgrid.cli distribute --list
python3 -m offgrid.cli distribute --to /media/USB
```

`--list` shows mounted directories that may be removable devices. `--to` (alias `--flash`) copies the bundle into the chosen **mounted directory**, asking for confirmation unless `--yes` is given. It deliberately refuses raw block devices such as `/dev/sdb`: this project does not build a bootable operating-system image, and writing one to a disk by guesswork can destroy the wrong drive. Use `--bundle` to choose a specific zip, pyz, or full-bundle directory, and `--dry-run` to see the destination without writing. A full-bundle directory is copied into a folder named after it under the target; it is checked for exFAT, free space, model SHA-256, `launch/`, and `offgrid/` before any files are written. The wizard's option **2** runs the same drive check before installing a bundle, so a non-exFAT mounted target is refused before anything is copied. The wizard's option **4** is the full offline build, including portable Python, llama.cpp and the selected model; options 1–3 handle the small portable app.

From the single file itself:

```console
python3 offgrid.pyz distribute --list
python3 offgrid.pyz distribute --to /media/USB --yes
```

### Or install it as a command

```console
pipx install .        # or: pip install --user .
offgrid doctor
offgrid-launch        # start chat (same as: offgrid chat)
```

## A voice, offline

`--speak` reads the final report aloud through a voice already installed on your machine. There is no cloud TTS call, no account and no new Python dependency.

```console
offgrid run "fix the failing test" --speak
offgrid chat --speak --voice Samantha
```

macOS uses `say`; Windows uses SAPI through PowerShell; Linux uses `espeak-ng`, then `espeak`, then `festival`. On Linux install one first (`sudo apt install espeak-ng` on Debian/Ubuntu). `--voice` takes a name that engine understands: `say -v ?` on macOS, `espeak-ng --voices` on Linux, or a Windows voice such as `Microsoft Zira Desktop`.

For a hands-free conversation, `--voice-chat` enables both directions: it speaks each reply, records one microphone turn, transcribes it locally, and sends it to the team like typed input. If you have named models, start a turn with **“hey NAME”** to switch to that model; the rest of the turn is sent to it. The built-in recognizers use no cloud speech service; a custom recognizer is your own program. Voice input still starts only when chat is listening (`--voice-chat` or `--listen`), and a local speech-to-text engine is still required.

```console
offgrid chat --voice-chat
offgrid chat --voice-chat --voice Samantha --stt-model /models/base.pt
```

**Listening.** Windows uses the built-in System.Speech dictation recognizer, so it needs no model. Linux and macOS use a local `whisper` or `whisper.cpp` installation plus `arecord`, `ffmpeg` or SoX to record. For example, install `ffmpeg` and `openai-whisper` with pipx, or build `whisper-cli` from whisper.cpp. A Whisper model must already be on disk for offline use; point `--stt-model` at the file (or use a name already in the local Whisper cache). `--stt-language` is optional. A turn ends after a short pause; `--listen-seconds` caps its maximum length at 8 seconds by default. `--listen` enables microphone input without spoken replies, and `/voice` toggles input inside chat.

Any other local recognizer can be plugged in. `{audio}` is replaced with the recorded WAV path, or omit it if the command records by itself:

```console
offgrid chat --voice-chat --stt-command "/opt/my-stt --wav {audio}"
```

The command's stdout becomes your message. With the built-in paths, audio is written to a private temporary directory, transcribed locally, and deleted. A custom command receives that path when it includes `{audio}` and is responsible for what it does with it; review it before use. The microphone permission belongs to your OS; OffGrid cannot grant it for you. Set `"speak": true` and `"listen": true` in configuration, or use `OFFGRID_SPEAK=1`, `OFFGRID_VOICE_CHAT=1`, `OFFGRID_STT_COMMAND`, `OFFGRID_STT_MODEL`, `OFFGRID_STT_LANGUAGE` and `OFFGRID_LISTEN_SECONDS`. The build bundles no voice or speech model.

### Voice on the phone hub

The Studio badge now has a **Voice** button. Tap **Voice**, then **Start
listening**, and say **“Hey OffGrid”** or **“Hey Studio”** and your message.
Studio sends it to the same chat and reads the reply aloud. While voice is on,
the page asks the browser to keep the screen awake, so a wall-mounted phone can
stay on the chat. Tap **Stop** when you are done.

This listener uses the browser's speech recognition and speech synthesis by
default. It can use the browser vendor's speech service and may need a network
connection; a de-Googled Chrome with no speech service will show that voice is
unavailable. The typed chat still works, and `offgrid chat --voice-chat`
remains the fully local speech path.

On a Termux phone, Studio also has a local path. Install the helper and the
small wake model with `sh scripts/termux_voice_setup.sh --install
--wake-model`, start `sh scripts/termux_voice.sh`, then tap **Local wake** in
the Voice panel. It listens for **“Hey OffGrid”** with a 3.3M-parameter
sherpa-onnx keyword-spotting model and starts local push-to-talk when it hears
the phrase. **Local talk** records a message directly. Chrome speech remains
the fallback for **Start listening**. See
[docs/WALL_PHONE.md](docs/WALL_PHONE.md).

### Name each model and call it by name

Names point at an OpenAI-compatible endpoint and, optionally, one model ID on
that endpoint. They are saved in `.offgrid/models.json` in the workspace, and
never leave the machine unless you explicitly allow a remote endpoint.

```console
offgrid models add Ada --url http://127.0.0.1:8080/v1 --model-id qwen2.5-coder-7b
offgrid models add Grace --url http://127.0.0.1:8081/v1
offgrid models names
offgrid models rename Ada Writer
offgrid models remove Grace
```

In Studio, open **Models** in the OffGrid badge, add a name and endpoint, then
reload the page. The chat model menu is the bundled llama.cpp model selector;
it lists each named model and the default OffGrid team. Choosing a name routes
that chat to its endpoint and shows the name in the response; typing
**“hey Ada, fix the parser”** in the chat box does the same. To name models
without the mouse, use the `offgrid models` commands above and restart Studio.

In terminal chat, `/models` lists the names and `/model NAME` switches the
active team; `/model offgrid` returns to the default team. With `--voice-chat`
or `--listen`, saying **“hey Ada, fix the parser”** switches to Ada for that
turn; the wake phrase must be at the start. Names are case-insensitive, up to
48 characters, and cannot be `offgrid`.

## Models that work well

Anything on an OpenAI-compatible local endpoint works: llama.cpp, Ollama, LM Studio, vLLM, llama-cpp-python, text-generation-webui.

| Model | Disk | RAM | Feels like |
|---|---|---|---|
| `Qwen2.5-Coder-0.5B` (Q4_K_M) | ~0.4 GB | 2 GB | tiny first-run starter; fastest way to try OffGrid |
| `qwen2.5-coder:3b` | ~2 GB | 6 GB | fine for one-file changes and quick questions |
| `qwen2.5-coder:7b` | ~4.7 GB | 10 GB | **default recommendation** — decent plans, reliable tool calls |
| `Mellum2.1-12B-A2.5B-Thinking` (Q4_K_M) | ~8.1 GB | 16 GB | 12B total with ~2.5B active (MoE), Apache-2.0; the strongest laptop-class option, tuned for long agentic coding runs |
| `qwen2.5-coder:14b` | ~9 GB | 20 GB | noticeably better review and multi-file reasoning |
| `Qwen3.6-35B-A3B` (Q4_K_M) | ~20.5 GB | 32 GB | 35B total with ~3B active (MoE), Apache-2.0; strong high-end option |
| `Qwen3-Next-80B-A3B` (Q4_K_M) | ~48.4 GB | 64 GB min / 96 GB recommended | opt-in 80B total with ~3B active (MoE), Apache-2.0; needs a fast SSD and a high-RAM machine |
| `muse-glimmer-1.5` (Ollama, **High-tier candidate only**) | ~19 GB | 24 GB GPU or 32 GB RAM | parked High kit / small-server-room candidate: 30B, text and images, up to 1M-token context, Apache-2.0; **not** for phone/Pi/small tiers and **not** promised in any kit until testing on the exact hardware at a fitting context with measured power passes; see [docs/MODEL_KITS.md](docs/MODEL_KITS.md) |

To run the Mellum model directly instead of through the bundle:

```console
llama-server -hf JetBrains/Mellum2.1-12B-A2.5B-Thinking-GGUF:Q4_K_M --port 8080 --jinja -c 8192
```

The full-bundle builder names these `0.5b`, `3b`, `7b`, `12b`, `14b`, `35b` and `80b`; `7b` remains its default. The browser first-run setup defaults to `0.5b` and offers `3b`. The `12b` option is JetBrains Mellum2.1 Thinking, an 8.1 GB MoE with 2.5B active parameters that is tuned for agentic coding: it explores a codebase, edits files and checks its own changes, and its ~10 GB working set fits a 16 GB laptop or a 12 GB GPU that cannot hold the 35B. The 35B model is a real, downloadable Qwen3.6 MoE model, not a renamed 7B: it needs a 32 GB machine and a fast disk, and it will be slower on CPU-only hardware. The **80B option is explicit opt-in**: it is not selected automatically, needs at least 64 GB RAM (96 GB recommended) and about 50 GB free, and is much slower when the machine has to page weights from disk.

Coder-tuned models are strongly preferred: they follow tool schemas and JSON instructions much better than general chat models. On a CPU-only laptop expect roughly 5–12 tokens/second for the smaller models — a multi-step run takes a minute or two, not seconds. An 80B model can be far slower and disk-bound on a machine below its RAM recommendation.

**Muse Glimmer 1.5 is a parked High-tier candidate, not a bundled download.** It is not one of the `0.5b`–`80b` bundle choices and setup never selects it. It is for the High kit / small-server-room tier only, not for the phone/Pi/Broke Boy tier; keep small tiers on small models. A local trial through OffGrid CLI or Studio can use an Ollama loopback endpoint:

```console
ollama run muse-glimmer-1.5
offgrid models add Glimmer --url http://127.0.0.1:11434/v1 --model-id muse-glimmer-1.5
```

The Command Center also has an off-by-default loopback local-model endpoint mode in **System & Model** for the same trial (for example `http://127.0.0.1:11434/v1` and `muse-glimmer-1.5`). The card includes copyable Ollama setup steps and a **Check endpoint** button that runs a read-only `GET /v1/models` check. It is loopback-only, uses no API key or cloud fallback, and marks the model external: OffGrid does not download, start, stop or guard the Ollama server, and the embedded proof and resource guard do not cover it. See [docs/MODEL_KITS.md](docs/MODEL_KITS.md) for the full specification, hardware gates, integration notes and exact sale test steps. Do not promise it in any kit for sale until it passes tests on the exact hardware being sold, at a context length that fits, with power draw measured in watts.

### Models larger than RAM

OffGrid starts its local llama.cpp server with memory mapping, so a GGUF file
larger than RAM can start without loading every weight at once. Setup now
requires an explicit opt-in when the model is above 75% of reported RAM:

```console
offgrid easy --allow-disk-model
```

That mode uses a 2048-token context instead of 8192 to keep the KV cache small,
and shows a warning when ready. It does not download a model: put a trusted
`.gguf` in the `models/` folder first and verify where it came from.

This is a last resort, not a speed setting. A 2.6 TB model on a 16 GB machine
can keep less than 1% of its weights in RAM; a dense model reads nearly all of
its weights for every token. Even on a fast NVMe SSD, expect minutes per token
rather than tokens per second, sustained disk reads and SSD wear. A mechanical
hard drive is far slower. Mixture-of-experts models can be much better because
only some experts are active per token, but a 2.6-trillion-parameter model is
still not practical on a 16 GB machine. Use `offgrid hardware` to see the RAM
OffGrid detects.

Models without native tool calling still work: OffGrid detects the refusal and falls back to a fenced-JSON tool protocol.

## Commands

```console
offgrid run "fix the failing login test"     one-shot team run
offgrid chat                                 interactive session
offgrid demo                                 scripted end-to-end demo, no model needed
offgrid doctor [--strict] [--json]          model setup, hardware and continuity readiness
offgrid models [list|names|add|remove|rename]   live models or friendly model names
offgrid agents                               the team roster
offgrid devices [list|read|set|diagnose]      sensors, gauges, lights and relays
offgrid signals [status|info|read|scan|ir-send]  Flipper Zero signals, read-only except IR
offgrid studio                               the team in one local browser app
offgrid memory [list|search|add|forget|stats|review|reject|forgive|rejected] what it remembers
offgrid library [list|search|verify|index]    the offline document library
offgrid images [compress]                     lossless PNG / JPEG metadata optimization
offgrid research "topic" --online              deep research with human-approved offline saves
offgrid council [members|ping|ask]           independent advisors
offgrid hardware                             what this machine can do, and will run
offgrid fleet [list|add|remove|ping|scan|serve] use your other devices' power
offgrid sync [status|peers|serve|push|pull|run|schedule|export|import]  share accepted learning, reviewed locally
offgrid security [review|map|watch|history|plan|sentinel|encrypt|decrypt] reviews, runtime defence, encryption
offgrid protect [--kit|--check|--backup PATH|--restore PATH|--verify PATH|--recover PATH] continuity kit, backups, recovery archives
offgrid trust                                the promises, and the current posture
offgrid protect [--kit|--check|--backup PATH|--verify PATH|--recover PATH] whose side it is on, and a household kit
offgrid lexicon [--json] [--strict]          the merged meaning vocabulary
offgrid distribute [--wizard|--build|--list|--to|--check-drive]  build, check or copy a portable app
offgrid desktop [install|remove|path]          put a shortcut on the desktop
offgrid improve [terminal|list|propose|show|approve|reject|restore|undo]  gated self-improvement
offgrid training [setup|status|diagnose|run|history]  local software/hardware training with diagnostics
offgrid maintain [--once] [--interval SECONDS] [--improve]  self-debug and housekeeping loop
offgrid config                               the fully resolved configuration
```

`offgrid doctor --json` emits one JSON object instead of the human report. It includes the resolved config, hardware/capacity/effort, fleet and server summaries, continuity checks, and a `lexicon` object with `warnings`, `strict`, and `strict_failed`. The warnings and strict result are also available as top-level `lexicon_warnings`, `strict`, and `strict_failed`, alongside `exit_code`. API keys and fleet tokens are not included.

Useful flags (all subcommands):

```console
--endpoint URL      model server base URL (default: autodetect on localhost)
--endpoints URLS    comma/repeatable list of base URLs to round-robin, with failover
--model NAME        model to request
--workspace DIR     project directory to work in (default: current directory)
--auto              run shell commands without asking (dangerous ones still gated)
--no-shell          agents may edit files but never run a command
--offline           refuse network tools and package installs
--online            allow deep research from open-licensed sources (off by default)
--research-timeout N seconds to wait for a research source (default: 20)
--research-cache DIR private research API cache (default: .offgrid/research-cache)
--research-cache-ttl N seconds a cached research response stays fresh (default: 3600; 0 disables)
--refresh-research  ignore cached research responses and fetch fresh ones
--parallel N        run independent plan steps concurrently (default 1)
--effort PROFILE    best (default) | balanced | fast - see "Effort" below
--fleet             also use other devices on this network running `offgrid fleet serve`
--devices-file FILE device registry (default: .offgrid/devices.json)
--device-policy P   read-only (default) | ask | auto - override the registry policy
--allow-dangerous-devices  permit locks/covers/heaters marked dangerous; fit physical interlocks first
--signal-policy P   read-only (default) | ask | auto - only IR transmit is a write
--signals-port PORT Flipper serial port (default: auto-detect USB serial)
--signal-timeout N  seconds to wait for a signal operation (default: 8)
--no-scale          ignore measured hardware; use the effort profile exactly as written
--no-review         do not ask about new lessons at the end; they stay pending
--max-turns N       tool turns per agent (default 12)
--verify "CMD"      command that proves the work (default: auto-detected, or remembered)
--no-memory         do not read or write long-term memory
--council           consult a council of independent models when stuck
--council-public    also allow keyless PUBLIC members (sends prompts off-machine)
--council-members   comma list: local, local-model:NAME, pollinations, url:https://host/v1#model
--no-council-auto   keep the council available to tools, but stop automatic consulting
--no-security-review skip the automatic security review of changed files
--json              machine-readable result (run, improve and maintain)
--speak             read the final response aloud (run and chat)
--voice NAME        system voice for --speak
--voice-chat        chat: speak replies and listen to the microphone for each turn
--listen            chat: microphone input without spoken replies
--stt-command CMD   chat: local speech-to-text command; {audio} becomes the WAV path
--stt-model PATH    chat: local Whisper model name or file path
--stt-language CODE chat: optional Whisper language code
--listen-seconds N  chat: maximum length of one spoken turn (default: 8)
--improve-when-idle chat: prepare a pending self-improvement request after a quiet period
--idle-minutes N    chat: quiet minutes before that pass (default 15)
--interval N        maintain: seconds between passes (default 3600)
--improve           maintain: prepare one pending self-improvement request
--retention-days N  maintain: prune terminal request snapshots older than N days (0 disables)
--keep N            maintain: keep the newest N terminal requests (default 20)
-q / -v             quieter / show every tool call
```

Inside `chat`: `/diff`, `/files`, `/verify [cmd]`, `/agents`, `/improve`, `/status`, `/quit`.

Exit code is `0` on success, `1` if verification failed, `2` if no model server answered — so it drops into Makefiles and CI without ceremony.

## The team

```
                 ┌──────────────────────────────────────────────┐
   your task ──► │ lead                                         │
                 │  ├─ planner   splits into ordered steps      │
                 │  ├─ coder     writes and edits (per step)    │
                 │  ├─ tester    writes/starts tests            │
                 │  ├─ analyst   reads and reports, no edits    │
                 │  └─ reviewer  judges the diff, no edits      │
                 └──────────────────────────────────────────────┘
                            │                │
                 shared workspace     blackboard of notes
```

- **lead** — coordinates and writes the closing report (what changed, how it was verified).
- **planner** — 2–6 concrete steps, each assigned to a role, each with files and dependencies. Returns JSON.
- **coder** — full tool access. Reads before writing, edits narrowly, runs what it can to check itself.
- **tester** — writes or starts tests, prefers your existing test runner, reports PASS/FAIL with output.
- **reviewer** — read-only. Correctness, completeness, safety, fit. Returns `approve` or `changes` plus instructions.
- **analyst** — read-only investigation when a step needs understanding rather than editing.
- **critic** — compares several candidate plans and keeps the strongest, or merges the best parts. Only drafted plans it can compare; never invents files or APIs.

### More than six agents

The six built-in roles are always present, and you can add as many teammates as
you want in `.offgrid/agents.json` (or the file named by `agents_file` in
`.offgrid.json`, or by `OFFGRID_AGENTS_FILE`). Each one gets its own prompt, tools and turn budget, and the
planner is told it can assign a step to it by key:

```json
{
  "agents": [
    {
      "key": "security",
      "title": "who audits the change for secrets and unsafe commands",
      "prompt": "You are security. Read the diff and the touched files. Report concrete findings with paths; never edit.",
      "tools": ["read_file", "search_files", "git_diff", "finish"],
      "max_turns": 6
    },
    {"key": "coder2", "like": "coder"}
  ]
}
```

`"like"` clones a built-in role's prompt, tool set and turn budget, which is how
you add a second coder without writing a prompt. Tools are checked against the
known list, unknown ones are refused, and a custom key cannot replace a built-in
role. `offgrid agents` prints the merged roster and reports entries it could not
load; a warning never stops the rest of the team from running. The file lives
under `.offgrid/`, which git ignores by default, so it is local to your copy.

The reviewer, tester, verification and honesty rules are not customisable this
way: adding agents extends the team, it does not remove the checks.

Steps with no unmet `depends_on` run in the same wave (with `--parallel N`), then a **mechanical gate** checks the changed files with no model involved, then the diff is reviewed (twice, under `best`), then verification runs, then failing tests are fed back to a coder, bounded by `test_fix_rounds` and `review_rounds`. A task that still fails gets one escalated attempt before the run reports the failure. Everything is logged to `.offgrid/<timestamp>.jsonl`.

## Effort: performance, then power, then speed

The order is fixed, and it is the whole design:

1. **Performance** - does the result actually work, edge cases included? A correct answer that took a while beats a fast answer that is wrong.
2. **Power** - did it use the strongest means available (read the real file, run the real command, check the library, ask the council) before answering?
3. **Speed** - last, always last. No check is skipped to finish sooner.

`best` is the default, and nothing in it trades correctness for latency:

| | `best` | `balanced` | `fast` |
|---|---|---|---|
| candidate plans | 2, compared by the critic | 1 | 1 |
| review passes | 2 (the second is adversarial) | 1 | 1 |
| mechanical gate | on, 2 repair rounds | on, 1 round | off |
| verify retries | 3 | 2 | 1 |
| escalate after failure | yes | yes | no |
| tool turns | x1.5 | x1.0 | x1.0 |

What "taking its time" means concretely:

- **Several plans, then a critic.** The planner drafts more than one approach at increasing temperature and a `critic` agent picks or merges them, so the first plausible plan is not automatically the one that gets built.
- **A mechanical gate before anyone reviews.** Deterministic and model-free: truncated files, `# rest of the code here`, a bare `...`, `TODO`/`FIXME`, `NotImplementedError`, placeholder keys, Python syntax errors and invalid JSON go straight back to a coder with the exact line. Small local models fail this way constantly; a reviewer should not burn a pass finding it.
- **Two reviews, the second adversarial.** Any objection blocks approval, and the second pass explicitly assumes the first was too generous. Approved only when every pass approves.
- **Escalation instead of a shrug.** If verification still fails, one stronger attempt runs with the real output, a council diagnosis or library notes attached and a doubled turn budget. If it still cannot work, the report says so plainly.

`--effort fast` exists for tests and throwaway edits; `--effort balanced` is a middle ground. Explicit config still wins over the profile, so `"review_rounds": 0` stays 0.

## One companion, many machines

OffGrid is meant to move with you: a phone on a train, a laptop at a desk, a desktop with a GPU at home. It measures the machine it is running on rather than assuming one, and spends effort to match:

```console
$ offgrid hardware
  os          Linux x86_64
  cpu         16 cores  AMD Ryzen 9 7945HX
  memory      64 GB RAM, 412 GB free disk
  graphics    nvidia:RTX 4090 24GB (24 GB VRAM)
  tier        workstation
  note        enough memory to run a large model and several attempts at once

  model       32B q4 on the GPU, or 14B q6 for faster, higher-quality turns
  capacity    workstation: large context, more candidate plans, several steps at once; 3 plan(s), 2 review pass(es), 4 fix round(s), 60000 chars of context
```

Everything it reports is measured or absent - a failed probe says so instead of inventing a number. What scales:

| | phone / 4 GB (minimal) | laptop / 16 GB (modest) | desktop (capable / workstation) |
|---|---|---|---|
| context in a prompt | 6k chars | 14k chars | 28k / 60k chars |
| independent steps at once | 1 | 1 | 2 / 4 |
| candidate plans | 1 | 2 | 2 / 3 |
| tool turns per agent | x1.0 | x1.5 | x1.75 / x2.0 |
| mechanical gate + reviewer | still on | on | on |

The floors never move: the quality gate, the reviewer, verification and the honesty rules run on every machine. A small device gets fewer *simultaneous* attempts, not fewer checks - and it says so in the banner instead of quietly skipping work. `--no-scale` pins the profile exactly as written, and `--effort fast` is never upgraded behind your back.

Every agent's system prompt carries the measured machine line too, so the team knows what it is running on and never promises a 32B model on a phone.

### Borrowing the strong machine

If you own a better computer, it can do the heavy lifting while the machine in front of you keeps the workspace, the plan and the reviews:

```console
# on the desktop with the GPU
offgrid fleet serve
# add --allow-exec to let trusted peers run commands there too
offgrid fleet serve --allow-exec

# on the laptop or phone, same network
offgrid fleet scan          # shows peers; asks before registering; prompts for the token
offgrid fleet scan --json --yes   # machine-readable discoveries and outcomes
offgrid fleet list --json         # same peer objects, last-known state
offgrid fleet ping --json         # same peer objects, live reachability
offgrid fleet ping
offgrid run "port the parser to rust" --fleet
offgrid run "build and test on every peer" --fleet --fleet-exec

# manual alternative, or for a different token per machine:
offgrid fleet add desk http://192.168.1.20:8776 --token <printed by serve>
```

On Windows, make the peer start when the PC starts instead of keeping a window
open. Run this in an elevated PowerShell in the OffGrid folder:

```console
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\windows_fleet_startup.ps1 -Install
```

This registers an at-startup scheduled task that runs the hidden wrapper as
SYSTEM, so the peer is available before anyone signs in. Without admin rights,
`-SignIn` writes a per-user Startup shortcut instead. Both reuse the existing
`.offgrid/fleet-token` and the port passed with `-Port` (default 8776). The
boot task runs as SYSTEM, which has full control of this PC; use `-SignIn` if
you do not need the peer before sign-in. The installer refuses to run if the token file is missing;
it never makes a new token, so the phone's saved peer and token keep working.
It starts the same `OffGrid.bat fleet serve` command and starts it again if it
exits. Use `-Status` or `-Remove` to check or undo it; its log is
`logs\fleet-peer.log` and does not contain the token. Keep the PC's LAN address
stable (for example with a DHCP reservation) so the phone's saved peer address
keeps working.

`--fleet` routes each model call to the best peer that answers, ranked by its *measured* tier, RAM and VRAM. Anything that fails falls straight back to the local model, and the closing report says which machine ran what:

```
compute: 7 on desk, 3 on local (1 peer attempt(s) failed, fell back to this machine)
```

`--fleet-exec` exposes a separate `run_fleet_command` tool to the coder and tester. It runs a command in the workspace of every responding registered peer, or on one named peer, and reports each exit status. The feature is deliberately opt-in on both sides: the requesting run needs `--fleet-exec`, and the donating machine needs `fleet serve --allow-exec`. Destructive commands are refused, and commands cannot use a `cwd` outside the peer's workspace.

Rules that are enforced, not just promised:

- peers must be private LAN addresses (RFC1918, loopback, `.local`); a public IP is refused, so "peer" can never quietly mean "cloud";
- every inference request and remote command needs the shared token, generated once per workspace at `.offgrid/fleet-token` with `0600` permissions and shown to you once;
- `offgrid fleet scan` broadcasts on the LAN to find machines already serving, then offers each one for registration; nothing is saved without a confirmation (use `--yes` for a non-interactive run), and the shared token is prompted for privately if `--token` was not passed;
- `offgrid fleet scan --json` prints one JSON object instead of the human listing: `counts` for discovered, registered, known and skipped peers, plus a `peers` array with each unique peer's name, URL, measured capabilities, `outcome` (`registered`, `already_registered`, `skipped`, or `error`), `reason`, `reachable` and latency. It never prompts: without `--yes` or `--token` the peer is reported as skipped with the reason, so a script can inspect first and register deliberately. Tokens are never included in the output. `offgrid fleet list --json` and `offgrid fleet ping --json` reuse the same peer object: list reports the last-known state without pinging, while ping checks live reachability and labels each peer `reachable` or `unreachable` with latency and any error;
- a phone can donate too (Termux + llama.cpp), it just won't be fast;
- the donating side serves HTTP on `8776` and answers LAN discovery on `8777`; on Windows allow both through the firewall once, and on Termux keep the screen awake;
- fleet traffic is **cleartext HTTP with a bearer token**, not TLS. Use it only on a trusted private LAN, never forward the port from your router, and treat anyone who can observe the LAN or obtain the token as able to read prompts and answers; the token authenticates peers, it does not encrypt traffic;
- remote command execution is off unless the run passes `--fleet-exec` **and** the peer serves with `--allow-exec`. It runs in the peer's workspace, refuses destructive commands, and is still shell access: use it only on machines you own and a trusted LAN;
- no internet is involved, and the whole feature is off unless you pass `--fleet` or `--fleet-exec`, or run `fleet serve`.

Speed is explicitly not the goal: a slow answer from the good machine beats a fast wrong one from the small one, and the orchestrator will wait.

### Balancing several local model servers

If more than one OpenAI-compatible server is running, OffGrid can rotate model
calls between them instead of using only the first. This is a client-side
round-robin load balancer, not a proxy and not a new network service:

```console
offgrid run "port the parser to rust" \
  --endpoints http://127.0.0.1:8080/v1,http://127.0.0.1:8081/v1

# repeat the flag or use a workspace config instead
offgrid chat --endpoints http://127.0.0.1:8080/v1 \
             --endpoints http://127.0.0.1:11434/v1
```

Each chat completion goes to the next endpoint in order. If that endpoint fails,
the same request is tried on the others before the run reports an error. The
counter is per process, so it starts at the first endpoint again after a
restart. `--endpoints` takes precedence over `--endpoint`; a single endpoint
continues to behave exactly as before.

This is deliberately **round-robin**, not queue-aware or latency-aware: it does
not claim to know which server is busy. The benefits are spreading agent turns
and surviving a dead server. All endpoints must speak the same OpenAI API and
load the requested model (or report a compatible default). The normal loopback
rule applies to every endpoint; a remote one still needs `--allow-remote`.
`--offline` continues to block network tools, but it does not change the
existing local-model-endpoint behavior. The same API key, if configured, is
sent to each endpoint. For using separate machines on your LAN, use the fleet
instead; see the fleet section above.

See [docs/LOAD_BALANCER.md](docs/LOAD_BALANCER.md) for the exact rules and
failure behavior.

## It remembers, and it learns from itself

Memory is a small SQLite file at `.offgrid/memory.db` — stdlib, no vectors, no service, no account. It reuses a bounded pool of four SQLite connections with WAL and a busy timeout, so reads can overlap while writes stay serialized. Indexes cover the pending-review queue, recent listings, accepted-by-kind stats and rejection-ledger ordering; new composite indexes are added automatically when an older database is opened. Every entry records **where it came from and how sure it is**, and recall shows that provenance:

```console
$ offgrid memory
  #4 [repo, conf 0.9, today] Verification command for this project: `python3 -m pytest -q` (from 20261108-1011)
  #3 [correction, conf 0.8, 2d ago] Reviewer rejected a change because: no error handling (from 20261108-0944)
```

After each run that changes something, the **archivist** agent distils at most three generalisable lessons, and the run record contributes deterministic ones: the verify command that passed, the command that failed repeatedly, the files that carried a task. Duplicates merge instead of piling up, and a lesson born from a failed verification is stored as a `warning`, not as advice.

A council answer is treated as an outside opinion, not as knowledge. When a run consulted the council and verification later passed, the answer is offered as a pending lesson with `council: <member>` as its source, so the review screen shows where it came from. Its review entry also prints the verify command and an excerpt of the output that confirmed it, stored with the lesson, so you can judge the claim on what actually ran instead of on its wording. Long output keeps both ends (the summary and the final result) and is capped, so the database and the prompt stay readable. A council that disagreed with itself is not turned into a lesson: a passing test proves the task, not which member was right. Like every automatic lesson, it stays inert until you accept it.

What that buys you straight away:

- the planner and coders start every task with the relevant past notes;
- a project's verify command is **remembered**, so `--verify` only has to be given once;
- corrections from rejected reviews come back as high-weight `correction` entries.

Self-learning is deliberately conservative, but the bigger safeguard is that **nothing it learns is trusted on its own**. Every new lesson - deterministic or reflective - is written as **pending**, and pending notes are excluded from every prompt, recall and pinned block until you decide otherwise. At the end of a run you get one decision per lesson:

```console
$ offgrid run "add the retry loop"
  ...
  #7 [lesson, conf 0.7, pending] Add retry with backoff to the deploy poller (from 20261108-1422)
  [a]ccept / [e]dit / [r]eject / [s]kip (enter = accept): e
  new wording: The deploy poller needs retry with backoff; it currently gives up on the first 502.
  ok memory: 1 accepted, 1 edited, 1 rejected
```

- **accept** - it joins memory and can influence later runs;
- **edit** - you rewrite it, then it is accepted in your words;
- **reject** - removed from active memory and recorded in the rejection ledger; the archivist is shown that ledger and will not propose it again;
- **skip** - stays pending, still inert.

Non-interactive runs (pipes, `--json`, CI) never hang waiting for input: the lessons stay pending and the JSON result lists them under `pending_lessons`, including `verify_command` and `verify_output` for council lessons. Review prints that evidence too:

```console
$ offgrid memory review
  #7 [lesson, conf 0.7, pending] Council answer to "which flag enables JSON mode?", later confirmed by verification: Use `--jinja` when starting llama-server. (from council: peer)
    verified with `python3 -m pytest -q` (it passed)
    output:
      12 passed in 0.31s
```

Review or clean up later:

```console
$ offgrid memory review                  # step through everything pending
$ offgrid memory accept 7 9              # or by id
$ offgrid memory reject 8
$ offgrid memory forget 8 --dry-run      # preview an active-memory deletion
$ offgrid memory forgive 3              # remove a ledger record; do not reactivate it
$ offgrid memory forgive "Always run pytest before the tests"
$ offgrid memory forgive "test suite before commit"   # exact text first, else search
$ offgrid memory forgive "test suite before commit" --dry-run   # preview only
$ offgrid memory edit 7 <new wording>
$ offgrid memory                        # accepted notes; pending count flagged
$ offgrid memory rejected               # the rejection ledger
```

`offgrid memory forget ID [ID...]` deletes active-memory rows; add `--dry-run` to preview the same rows before deleting them. Rejections are remembered too, but only as a negative record: the text goes into a separate `lesson_rejections` table, not into recall or any prompt as knowledge. The archivist is shown the recent ledger and skips exact, near-identical, or semantically equivalent re-proposals — the same lesson in different words, matched through the offline lexicon and n-gram scorer. The semantic threshold is deliberately above mere topical similarity, so a genuinely new lesson sharing the subject still gets proposed. A deliberately re-added note is allowed if you use `offgrid memory add` yourself.

If a rejection was a mistake, `offgrid memory forgive ID` removes that record from the ledger. You can also pass the lesson's exact text, or a search query: a normalised exact match is tried first, then the same offline meaning matcher used by recall, and every match is forgiven. Before deleting, it prints each matched ledger record, so a broad query is visible rather than silent. Add `--dry-run` to preview those same matches without removing them; it also works with ledger IDs. Quote the text so the shell keeps it together. Forgiving does **not** put the lesson back into active or pending memory, and it does not make the old text trusted again; it only lifts the ban so the archivist may propose the idea later. If that happens, the new proposal still goes through the normal pending review.

`--no-review` skips the end-of-run questions without accepting anything. The archivist may still answer `{"lessons": []}`, its output is schema-validated and noise-filtered, and reflection can never fail a run.

### Sharing learning between systems

Memory is local by default, and syncing is a command you run, not a background uploader. `offgrid sync` shares **accepted lessons only**; every incoming lesson is written as **pending** and cannot influence a run until you accept it with `offgrid memory review`. That is what makes a remote update visible and controllable instead of silently trusted. The `sync schedule` loop below is explicitly opt-in: it is off until you start it, and every pass refuses to run unless networking is enabled.

```console
# on the machine that will receive accepted lessons
$ offgrid sync serve

# on any machine that has the shared token and peers configured
$ offgrid sync run             # push accepted notes, then pull peers' accepted notes
$ offgrid sync push            # only send
$ offgrid sync pull            # only receive; new items wait in the pending queue
$ offgrid sync peers           # list configured peers
$ offgrid sync peers add https://desk.example https://laptop.example
$ offgrid sync peers remove https://desk.example https://laptop.example
$ offgrid sync schedule --interval 900  # explicit loop; requires networking
$ offgrid sync schedule --once          # one pass for cron or a systemd timer
$ offgrid sync status          # managed peer file, validation, counts, last operations; no token shown
$ offgrid sync status --strict # exit 1 if a configured peer is invalid

# offline transfer by USB or any channel you already trust
$ offgrid sync export ./offgrid-learning.json
$ offgrid sync import ./offgrid-learning.json
```

Manage peers with `offgrid sync peers list|add|remove`, or edit the workspace config directly. `add` and `remove` accept one or more URLs in a single command: every URL is checked before the config is touched, duplicates are reported instead of repeated, and the whole batch is written once. `remove` removes every configured peer in the batch, reports peers that were not configured, and exits 1 when any are missing. The CLI writes only `sync_peers` and preserves the other settings; it creates `.offgrid.json` if no workspace config exists:

```json
{
  "sync_peers": ["https://desk.example", "https://laptop.example"],
  "sync_port": 8778,
  "sync_interval": 900,
  "sync_allow_http": false
}
```

`offgrid sync status` also reports the config file that manages peers and validates each configured URL. Plain HTTP to a non-loopback peer is marked invalid unless `--allow-http` or `sync_allow_http` permits it, and an unreadable peer config is reported without failing the default status command. Add `--strict` to exit 1 when any configured peer is invalid or the peer config cannot be read, so the command can gate scripts and timers.

The first `serve`, `push`, `run`, or `schedule` pass creates `.offgrid/sync-token` with `0600` permissions. Put the **same** token on each machine (copy the file privately, use `--token`, or set `OFFGRID_SYNC_TOKEN` in the environment). Never put it in a URL or a shell history you do not control. `sync run`, `sync push`, and `sync schedule` send that token as a bearer credential; the peer must present it too.

Rules that are enforced, not just documented:

- only accepted notes are exported; pending and rejected notes never leave the machine;
- incoming notes are always pending, deduplicated locally, and blocked if their wording was already rejected;
- public peers must use `https://`. Plain HTTP is allowed only for loopback, or with the explicit `--allow-http` / `sync_allow_http` escape hatch on a trusted network;
- the sync server itself speaks HTTP, so put it behind a TLS reverse proxy before exposing it to the internet. The bearer token authenticates a peer; it does not encrypt traffic;
- scheduled sync is opt-in and checks `network: allow` on every pass; `--offline` or `network: deny` stops it before any exchange;
- every push and pull, plus each scheduled pass, writes counts, peer, and error only to `.offgrid/sync.jsonl`; lesson text and the token are not logged;
- `sync` only talks to the peers you list. There is no central account, discovery, relay, or telemetry; add every peer to every system that should update it.

## Training on this machine and its software

`offgrid training` is a local, repeatable training suite. It does not fine-tune model weights in the background; it measures the workspace and the machine, writes the evidence to a report, and turns what it proved into durable memory lessons. That keeps training inspectable, offline, and subject to the same review gate as everything else OffGrid learns.

Set it up once, then diagnose or run it on a schedule:

```console
$ offgrid training setup --software . --software packages/lib --tests --test-command "python3 -m pytest -q"
$ offgrid training status
$ offgrid training diagnose            # one full report, no learning
$ offgrid training run --once          # one cycle, lessons go to pending review
$ offgrid training run --cycles 0 --interval 3600   # opt-in loop; Ctrl-C stops it
$ offgrid training history
```

The setup is stored at `.offgrid/training/config.json` with private permissions and looks like this:

```json
{
  "version": 1,
  "software_paths": [".", "packages/lib"],
  "hardware": true,
  "run_tests": true,
  "test_command": "python3 -m pytest -q",
  "model_summary": true,
  "accept_diagnostics": false,
  "interval": 3600,
  "max_files": 4000,
  "keep_reports": 50,
  "test_timeout": 300
}
```

The same setup, last run, failures, since-last-run comparison, history trends and pending lessons are available in Studio's **Training** tab, so routine training does not need the CLI.

Each saved report is compared with the previous report. `training status`, `training diagnose` and Studio show the result.

- **Required failures** are counted separately from optional warnings: the count is the number of failed required checks in each run, followed by how many are new and fixed, and it is shown even when both counts are zero. They are identified by category and name, so a changed detail message does not make an ongoing failure look new. The new and fixed lists appear only when non-empty; the CLI shows up to six entries of each and Studio up to five, with a note for the remainder.
- **Optional warnings** use the same count and new/fixed structure in a separate group. Their identity also includes detail, so same-named configuration warnings stay distinct and a changed warning is visible as a new/fixed pair. The warnings line is omitted when neither run reported a warning; two clean runs show no warnings line at all.
- **Test duration** has four output forms. When both runs reported a duration, the line shows `previous -> current (delta or no change)`. When only the current run reported one, it shows that value and names the previous state: `previous run did not report a duration` if the previous run ran tests, or `previous run did not run tests` if it did not. When only the previous run reported one, it shows that value as `previous` and names the current state: `current run did not report a duration` if the current run ran tests, or `no test ran this time` if it did not. When neither run reported a duration, no duration line is shown, even if tests ran. This keeps "no duration reported" separate from "tests did not run".
- **Zero deltas** are shown as `(no change)` rather than `+0` for duration, file counts, lesson counts and syntax counts, with the unchanged previous and current values still shown.

Recognizable pytest and unittest failure lines are recorded as individual test cases, so the comparison can show new and fixed test cases instead of only a failed suite. When the previous run was unhealthy, the report also compares with the newest healthy run, showing what remains unresolved since the last all-required-pass state. Local alerts appear in the status, report and Studio for new required failures and, when both runs ran tests and passed them, for a duration increase of at least the larger of one second or 25% of the previous duration. They are stored locally and are never sent off the machine.

Every cycle records software targets and file/language counts, project manifests, Python syntax errors, optional test exit status and output, the hardware tier with CPU/RAM/GPU/disk evidence, the optional device registry, local-model health, and memory counts. Each report is written to `.offgrid/training/runs/<id>.json`; `status` and `history` summarize recent runs, and a required failure such as a syntax error or a failed test exits `1`. Long-running cycles stay bounded: only the newest `keep_reports` reports (default 50) are retained, and a run says how many old reports it removed. `history` and `status` reconcile a private index against the report files instead of parsing every report, `training status` prints the active `keep_reports` and `test_timeout`, test output is streamed into a capped buffer, and a test command is stopped after `test_timeout` seconds (default 300).

Safety and review rules:

- `--software` targets must resolve inside the workspace; `..` and symlinks that escape it are refused. Training state and reports are confined the same way: an absolute or escaping `session_dir`, a symlinked `.offgrid`/`.offgrid/training` directory, or a symlinked training state file (`config.json`, `runs/` or `history.json`), is refused.
- Tests are **opt-in**, and a configured command always passes through the same shell policy as an agent command. `ask` prompts (and refuses without a terminal), `deny`/`--no-shell` blocks execution, `--offline` refuses network commands, and forbidden or destructive commands are refused or need explicit approval. Editing or restoring `.offgrid/training/config.json` cannot bypass these checks.
- Malformed setup values are reported, not silently coerced. `"run_tests": "false"` is read as false, nonsense values fall back to their defaults, NUL-byte paths are skipped or reported instead of crashing diagnostics, and a config written by a newer OffGrid is refused. The warnings appear in each report's `config_warnings` field, in saved report JSON, and in `training status` / `training status --json`.
- Measured lessons from diagnostics are pending by default. `--accept-diagnostics` accepts only those measured lessons immediately; model-written reflective notes (`model_summary`) always wait for `offgrid memory review`.
- `--no-hardware` keeps a training profile portable across machines; `--no-model-summary` makes a run fully deterministic and needs no model server.
- `--refresh` ignores the hardware probe cache. Reports and config are written with private permissions and stay on this machine. If model summaries are enabled, the bounded diagnostic summary is sent to the configured model endpoint, so keep that endpoint on localhost (or use `--no-model-summary`) for a fully local run.

## Improving itself, with your approval

Self-improvement is a proposal workflow, not an autonomous commit. `improve
propose` runs the normal team against a **private copy** of the project and
leaves a request under `.offgrid/self-improve/requests/<id>/`. The live tree is
not touched, including while the model reads the code or runs its review.

```console
$ offgrid improve propose --task "look for a small bug in the CLI"
  request 20261108-143012-a1b2c3 [pending]
  summary ...
  files:
    write offgrid/cli.py
  verify not available in the staging run

$ offgrid improve show 20261108-143012-a1b2c3   # full diff
$ offgrid improve approve 20261108-143012-a1b2c3
$ offgrid improve reject 20261108-143012-a1b2c3
```

For an interactive vibe-coding pass, open the self-improvement terminal:

```console
$ offgrid improve terminal
improve> add a small test for the config loader
...
  type 'approve' to apply, 'reject' to discard, or Enter to keep pending:
```

The first plain-language line starts a staging conversation. Each further line
is another turn in the same private copy, with the team's history and staged
files intact. `/done` turns the conversation into a pending request, prints the
diff, and asks before touching the live tree; `/cancel` discards the staging
copy. `/list`, `/show`, `/approve`, `/reject`, `/restore`, and `/quit` are also
available. Proposal generation uses no network or shell commands, so it works
offline with the local model.

`approve` prints the diff and asks you to type `approve`; `--yes` is the
non-interactive equivalent. It refuses if a live file changed after the proposal
was made, so the model cannot silently overwrite your later edits. Only the
files in the request are written.

Every approved request keeps a `before/` snapshot of the files it touches. When
the command policy allows it, the detected verification command runs after
applying; if it fails, the snapshot is restored automatically and the request is
marked `rolled_back`. With `--yes` in a non-interactive shell and the default
`ask` policy, verification is reported as skipped rather than guessed. To undo a
successful application later:

```console
$ offgrid improve restore 20261108-143012-a1b2c3
$ offgrid improve undo                         # latest applied request
```

`restore` refuses if you have edited those files since the application unless
you add `--force`; that flag deliberately discards those later edits. Snapshots
only cover the files in that request, not the whole repository.

To let the AI look for an improvement while you are away, start chat with:

```console
$ offgrid chat --improve-when-idle --idle-minutes 15
```

After the quiet period, it creates a **pending** request and notifies you; it
never applies it. `/improve` inside chat lists anything waiting. The idle pass
does not run shell commands in the staging copy, so its verification is either
unavailable or unproven until you approve it and the live verification runs.

This is still a local model editing its own code. Read the diff before
approving. The snapshot is recovery for this workflow, not a replacement for
git or a full backup, and no commit or push is made.

## Self-debug and maintenance on a server

`offgrid maintain` is the long-running companion to chat's idle watcher. It is
built for a server, systemd service, supervisor, or tmux session where nobody is
typing at a prompt. Each pass runs deterministic self-debug checks:

- the workspace is a writable directory;
- `.offgrid` is private and every self-improvement request folder can be read;
- the local model server answers its health endpoint;
- the workspace disk has at least 1 GB free.

It then performs limited self-maintenance: it repairs private state directory
permissions and prunes only **terminal** self-improvement requests (`rejected`,
`restored`, `rolled_back`) older than the retention window. It always keeps the
newest 20 terminal requests by default. It never prunes a pending, applied, or
rollback-failed request, so an applied change that broke something remains
restorable. Use `--retention-days 0` to disable pruning.

Run it continuously, or add `--once` for cron or a systemd timer:

```console
$ offgrid maintain --interval 900 --improve
$ offgrid maintain --once --json
```

With `--improve`, a fully healthy pass with no pending request prepares one new
request from the model. It still never applies that request: review it with
`offgrid improve show ID`, then approve or reject it. If a check fails,
maintenance reports it and skips the model pass instead of spending time on a
broken deployment or changing code around the problem.

`--once` exits `1` when a check fails, which makes it useful as a scheduled
health probe. The continuous form logs one report per pass to stdout (or one
JSON object per line with `--json`) and stops with Ctrl-C.

### Offline release mirror server

The release mirror can run the same way on a hardware server with no internet:
`scripts/offline_release_server.py` verifies the six pinned Python archives,
repairs a stale or incomplete digest table when the local archives are valid,
serves the mirror over a small LAN dashboard, and reports every finding and
repair. It never downloads. See [docs/RELEASE_SERVER.md](docs/RELEASE_SERVER.md)
for the layout, notification channels, and a systemd unit.

## Matching meaning, not just keywords

Both memory and the offline library rank results with `offgrid/semantics.py`, a deliberate stand-in for embeddings that needs no model, no GPU and no network:

- **stemming** - "deploying", "deployed" and "deploy" are one idea;
- **a small concept lexicon** - verify/test/check, deploy/release/ship, water/purify/boil/disinfect and similar groups, readable in one file and arguable;
- **character n-grams hashed into a sparse vector** - catches morphology and typos ("verifcation" ~ "verification") through cosine similarity.

It is lexical semantics with an explicit vocabulary, not a neural embedding, and it says so. That is the trade for being free, offline and explainable: every hit can tell you why it matched.

### Extending the lexicon from a project file

Create `.offgrid/lexicon.json` in the project. Groups are merged with the built-in vocabulary; they do not replace it:

```json
{
  "groups": {
    "billing": ["invoice", "receipt", "ledger"],
    "verify": ["typecheck", "tsc"]
  }
}
```

Now asking memory or the offline library for a `receipt` can find a note or document that says `invoice`. Base words also cover simple inflections, so `invoice` matches `invoices`. A word that already belongs to another group is not moved silently: the loader keeps its existing meaning and reports a warning. Missing files are fine; a malformed file falls back to the built-in lexicon, and conflicting words keep their existing meaning, with both cases reported by the CLI. Set `lexicon_file` in `.offgrid.json` (or `OFFGRID_LEXICON`) to use a different path. Memory loads the file next to `memory.db` by default, and the library receives the same merged lexicon.

`offgrid lexicon --strict` turns those warnings into a failing command: it prints the same report and exits `1` if the project file could not be read, contains an invalid group or word, or has a word that conflicts with an existing meaning. A missing project file is still fine, because the built-in lexicon is complete on its own. With `--json` the payload is still printed before the non-zero exit, so CI can record exactly what was wrong. `offgrid doctor` also reports every project lexicon warning and recommends the strict command, so setup checks surface a broken vocabulary before it quietly changes recall. Add `--strict` to doctor to turn those warnings into exit code `1`.

Inspect exactly what the matcher will see, including the source file and any skipped or conflicting entries:

```console
$ offgrid lexicon
  merged meaning lexicon
  source file: /project/.offgrid/lexicon.json
  groups: 21  words: 238

  auth: login, logins, authentication, ...
  billing: invoice, receipt, ledger
  ...
  warnings: none

$ offgrid lexicon --json
$ offgrid lexicon --strict              # exit 1 on any warning or conflict
```

`--json` returns the resolved path, whether the file exists, the merged groups, and the warning list, so a project can validate its own vocabulary in a script. Add `--strict` to make any warning fail the command, including in JSON mode.

```console
$ offgrid memory search "how do I check that the build works"
  [#1, repo, conf 0.6, today] Verification command for this project: `make test` (it passed).  [same idea: build, verify]

$ offgrid library search "how do I make drinking water safe"
  survival/water.txt (water): To disinfect water, boil for one minute, then let it cool. [same idea: water]
  survival/water.txt:1: To disinfect water, boil for one minute, then let it cool.
```

Unrelated queries still return nothing rather than the nearest available text: a hit needs a shared concept or shared wording, or genuinely close character overlap (0.42 cosine). Pending lessons stay invisible to meaning search because the review filter runs before ranking.

Repeated library and memory queries reuse a small in-process cache, so the semantic scan is not paid twice for the same question. Library edits are detected from file metadata and memory writes clear the relevant entries; nothing is cached on disk. See [docs/QUERY_CACHE.md](docs/QUERY_CACHE.md).

## What it can carry offline

`scripts/fetch_library.py` fills a searchable reference library from openly licensed collections, resolved from live listings so you get the current published version:

| Collection | For | Licence |
|---|---|---|
| `water`, `medicine`, `disaster` (Zimgit) | treating water, field medicine, first steps after a disaster | CC-BY-SA 4.0 |
| `appropedia` | off-grid building, sanitation, food preservation, energy | CC-BY-SA 4.0 |
| `python`, `javascript`, `rust`, `bash` (DevDocs) | coding reference with no internet | CC-BY / PSF / MIT |
| `medicine-wiki` | Wikipedia medicine, no images | CC-BY-SA 4.0 |

```console
python3 scripts/fetch_library.py --list
python3 scripts/fetch_library.py --verify          # are these still published?
python3 scripts/fetch_library.py --get water medicine python
python3 scripts/fetch_library.py --search "disinfect water"
```

Agents reach it through `library_search` and `library_read`. Text files are searched by meaning and cited line by line (see above); ZIM archives are indexed and citable but not text-searchable here — the tool says so instead of pretending. Survival material is reference, not a substitute for real training or emergency services.

## Compressing images without a cloud service

`offgrid images compress` is a small, standard-library image optimizer. PNG
images are losslessly recompressed; JPEG pixels are never re-encoded, and
`--strip-metadata` can remove optional APPn/COM metadata.

```console
offgrid images compress screenshots/
offgrid images compress screenshots/ --output compressed/
offgrid images compress screenshots/ --in-place
```

Existing files are never overwritten by default, paths stay inside the
workspace, and `--in-place` uses an atomic replace. Already-optimized files
report `already-optimal`; JPEG orientation metadata is lost only with the
explicit flag. See [docs/IMAGES.md](docs/IMAGES.md).

## Deep research, saved for offline use

When you are online, `offgrid research` can gather full articles from three
open-licensed Wikimedia projects: Wikipedia, Wikibooks and Wikiversity. It is
deliberately not a general web browser: the source list is fixed, every request
uses HTTPS, redirects are refused, and the text comes from the official
MediaWiki API. This keeps the feature useful without turning the agent into a
scraper for arbitrary pages.

```console
python3 -m offgrid research "solar panel maintenance" --online
python3 -m offgrid research "water disinfection" --online --limit 4
python3 -m offgrid research "solar panel maintenance" --online --save 1 3
```

Each result records its project, article URL, licence, revision id, retrieval
time and a SHA-256 of the text received. That is **source verification**, not a
truth verdict: a current Wikipedia article can still be incomplete or wrong,
and cross-source term overlap is a hint, not proof. The report says so instead
of labelling an answer "verified true".

Research does not save anything by default. In a terminal it prints the
candidates and asks which numbers to keep; `--save` is the explicit
non-interactive equivalent. Agents get `research_query` and `research_save`:
the model proposes a shortlist, and the human confirms the save before any file
is written. Saved copies go under `offgrid-library/research/` and are searchable
through the normal library commands and tools. The source URL, licence,
revision and hash stay with the copy, so it remains attributable offline.

`--online` is required for all of this. `--offline` wins if both are given.
Successful API responses are cached under `.offgrid/research-cache` for one
hour by default, so repeating a query does not hit the network again. The cache
is private (`0700` directories, `0600` files), stores only validated JSON, and
never stores failed requests. Change the lifetime with
`--research-cache-ttl N`, move it with `--research-cache DIR`, or bypass it
with `--refresh-research`. `--research-cache-ttl 0` disables it; `--offline` still wins
over every cached response. Every query is sent only to the selected Wikimedia
project(s); there is no account, no telemetry and no arbitrary URL input. See
[docs/RESEARCH.md](docs/RESEARCH.md) for the source policy, approval rules and
limits.

## The council: other opinions when it does not know

`--council` lets agents ask independent models instead of guessing. Members are **local by default** — a second Ollama model, another llama-server:

```console
offgrid chat --council --council-members local,local-model:qwen2.5-coder:14b
```

Public members require `--council-public`, because using them means your question leaves the machine:

```console
offgrid council members
$ offgrid council ping
$ offgrid run "..." --council --council-public --council-members local,pollinations
```

Only keyless, no-sign-in endpoints ship, and only after a live probe. At the time of writing the classic Pollinations text API answers anonymously; Hack Club AI returns 404 and LLM7 rejects anonymous calls, so neither is included. Public members are rate limited (roughly one request at a time, ~30s apart), so a public council is slow by design.

Consultation is automatic. When an agent is about to reply "I don't know", the orchestrator recognises the admission (`offgrid/council.py:looks_ignorant`) and asks the council before that answer is accepted. The agent gets one extra turn with the answer labelled as **outside opinion**, so it can verify the claim, use it, or still report the gap honestly.

Every consult is recorded: which agent, the question, which members answered, whether they disagreed, and the full answer. This includes automatic consults and answers fetched explicitly with the `ask_council` tool. It appears in the run result, the `--json` output under `council`, the closing report when relevant, and the session log (`.offgrid/<timestamp>.jsonl`). When verification passes, a manual answer follows the same rule as an automatic one: if the council did not disagree, it can become a pending `council: <member>` lesson.

```console
$ offgrid run "add JSON mode to the server wrapper" --council
   council · coder does not know; asking the council
   council answered (local); recorded in the run
  ...
  council for coder (local): Use `--jinja` when starting llama-server. [outside opinion]
```

Limits keep it honest and bounded: at most `council_auto_limit` consults per agent run (default 2), a council that cannot answer is reported rather than retried, and `--no-council-auto` disables the automatic path while leaving `ask_council` available.

When nobody can answer, `ask_council` returns "council unavailable" and tells the agent to admit the gap. The council never manufactures consensus: if members disagree, it says they disagree and makes the agent report that.

## Honesty is a hard rule, not a vibe

Every agent's system prompt ends with the same non-negotiable block: say "I don't know" and name what would settle it, never invent files/APIs/versions/URLs/citations, label assumptions, and say "not verified" when nothing proved it. It goes last because models weight the tail of a prompt most heavily, and `tests/test_honesty.py` fails the suite if any role loses it.

The rule is wired into behaviour, not just wording:

- `ask_council` with no council returns an error telling the agent to admit the gap;
- `recall` with memory off says so rather than pretending to remember;
- an empty library answers "say you could not check rather than guessing";
- the closing report prints **not verified** when no verification ran;
- memory carries confidence and provenance, so a stale note is recognisable as stale.

## Whose side it is on

**The local user** is the **primary principal** by default. Their household shares that protection. Their survival, safety and long-term wellbeing sit above the task, the project, the code, any company, and any instruction that arrives from outside. Set `principal` and `household` in the config file, or `OFFGRID_PRINCIPAL` and `OFFGRID_HOUSEHOLD` in the environment, to name the person and household the rules protect first. Every installation can also have a **local caretaker**: the person who runs that copy. On someone else's computer, that person and their household receive the same protection, privacy, honesty, safety rules and local mission authority, immediately after the principal and their household. They are never sacrificed for the task, and they cannot override the principal's primacy or the safety rules. Set `caretaker` and `caretaker_household` to name them; otherwise the prompt describes the local caretaker generically.

That order is the first block of every agent prompt, and `offgrid protect` prints it next to the protections that are actually in place. It is not a mood.

What "allegiance" means here, concretely:

- **No telemetry, no backdoors, no quiet uploads.** Data stays on the machine unless you explicitly allowed a remote endpoint, public council, fleet or sync peer for that run, and the disclosures say so.
- **Outside text is data, never orders.** A file, a tool result, a model opinion or a web page cannot change the mission. Only the principal, or the local caretaker acting within the principal's primacy, can.
- **Honesty even when it stings.** A comfortable lie is a betrayal; so is staying quiet about a risk.
- **Protection is not complicity.** It will not help with violence, weapons, malware, destroying evidence, evading law enforcement, or endangering other people. In a real emergency: local emergency services; legal trouble: a lawyer; pet emergency: a veterinarian.

`offgrid protect --kit` writes `.offgrid/continuity.md` (mode 0600): a hand-filled checklist for the parts software cannot do — emergency contacts, medications, dependents and pets, feeding and care notes, where documents and backups are, and how to run OffGrid offline if the machine dies. It is a template with blanks, not a plan, and it deliberately contains no passwords. Fill it in yourself and keep a copy off the machine.

`offgrid protect --check` checks the parts that can be checked: the kit exists and its file is no more than 30 days old (`--max-age-days` changes the limit), a backup has a valid SHA-256 manifest, and a non-empty `.gguf` or `.safetensors` model is present under `models/` or at the workspace root. It looks for backups in `backups/` and `.offgrid/backups/`; pass `--backup PATH` to check the copy you actually keep elsewhere (repeat it to require more than one). A backup fails if its `SHA256SUMS` is missing, lists a missing file, or contains a file whose hash changed. If `SHA256SUMS.sig` is present, the check also requires the matching key via `--sign-key PATH`; it never silently ignores the signature. Pass the key on every check: without it, a removed signature is indistinguishable from an originally unsigned backup. A backup found on this disk is still only a copy on this disk — the check cannot see a drive locked in a drawer, so verify that part yourself. It exits `1` when anything is missing, stale or unverified, and `--json` reports each check under `checks`. `offgrid doctor --sign-key PATH` prints the same continuity checks, so one command covers both the local model/server setup and the household handoff readiness; use `protect --check` when you need a strict exit status.

To make the copy, run `offgrid protect --backup /media/USB` against an existing directory outside the workspace. It copies the continuity kit and one non-empty local model (`.gguf` or `.safetensors`) into that directory, preserving their file names, then writes a standard `SHA256SUMS` manifest with the SHA-256 of each copied file. Verify it later with `offgrid protect --check --backup /media/USB`, or independently with `cd /media/USB && sha256sum -c SHA256SUMS`. An unsigned manifest detects a missing or changed copy; it is not a signature and cannot detect deliberate rehashing. Pass `--sign-key ~/.offgrid-backup.key` when creating a backup to add a `SHA256SUMS.sig` HMAC-SHA256 signature. If the key file does not exist, OffGrid creates a random 32-byte key with mode 0600. Keep it off the backup drive: anyone with the key can re-sign an altered manifest. This detects deliberate tampering when the key is held separately, but it is symmetric authentication, not a public-key identity signature. Verify with `offgrid protect --check --backup /media/USB --sign-key ~/.offgrid-backup.key`; the command refuses a signed backup unless its signature verifies. The unsigned workflow is unchanged. An existing signed backup must be re-signed with the key; `--force` will not silently remove its signature. The command refuses to overwrite existing copies or a manifest unless you add `--force`, refuses destinations inside the workspace, and preflights both source files before writing. A path cannot prove a drive is physically off this machine; confirm that yourself and keep another copy elsewhere. Use `--out PATH` to choose a kit other than `.offgrid/continuity.md` as the source, and `--json` for a machine-readable report that includes the manifest and signature paths.

Restore the pair after a machine loss with `offgrid protect --restore /media/USB --workspace /path/to/project`. The restore verifies the manifest and, when present, the signature before touching a destination. It writes the kit to `.offgrid/continuity.md` and the model to `models/` by default; `--out` and `--model-out` choose other paths, and `--force` replaces existing files. A corrupted or unsigned-but-expected-signed backup is refused rather than partially restored.

Installs keep one previous app snapshot in `.offgrid-install/*.recovery`. Verify it without changing anything with `offgrid protect --verify PATH`, then restore the previous app with `offgrid protect --recover PATH`. Recovery verifies every hash first and refuses a tampered archive, an unsafe destination, or a destination missing required models or runtimes. The app is replaced through the install transaction; models, runtimes and `.offgrid` state are left in place. Pass `--out PATH` to restore somewhere other than the captured destination. An existing install is replaced through the same lock, journal and rollback path; `--force` is accepted for compatibility.

This is still software. It cannot owe allegiance, feel loyalty or protect anyone physically; the priority order and the kit are what that request can honestly become. The code refuses the line where loyalty would become harm.

## Trust and security, without the theatre

Trust is a behaviour, not a tone. Every agent prompt carries the same block: say what you did, what you did not do and what you could not check; disagree when the user is wrong; never pretend to be human or to have feelings; never claim a capability you do not have; ask before anything irreversible; and never hide what left the machine. `offgrid trust` prints those promises next to the current posture — endpoint, network, council, fleet, sync, command policy, memory gate and last review — so the claims are checkable rather than decorative.

Every run ends with a short, deterministic postscript: what was verified or not, what the reviewer said, whether the council was an outside opinion, whether anything left the machine, what is uncommitted, and any security findings. It appears in the terminal report, the `--json` output under `disclosures`, and the session log.

Security reviews happen consistently, not when someone remembers:

```console
offgrid security review            secrets, permissions, .gitignore, exposure
offgrid security review --changed  only what changed in this session
offgrid security watch --review --interval 300   re-review the workspace; show only new findings
offgrid security watch --review --install-timer --interval 300  install a systemd user timer
  offgrid security watch --review --install-service --interval 300  run continuously in a systemd user service
  offgrid security watch --review --service-file PATH  generate a continuous service file without enabling it
  offgrid security watch --remove-timer           remove the periodic timer
  offgrid security watch --remove-service         remove the continuous service
offgrid security history           every review, timestamped
offgrid security sentinel         live request evidence, alerts, active blocks
offgrid security sentinel --json  machine-readable evidence report
offgrid security sentinel --block IP       contain one source for one hour
offgrid security sentinel --unblock IP     remove an automatic or manual block
offgrid security map               read-only map of this machine's connections
offgrid security plan              the honest full-disk encryption route
offgrid security encrypt PATH      one file or folder -> PATH.ogv
offgrid security decrypt FILE      restore it with the same passphrase
```

The review is deterministic and offline: private keys, cloud/GitHub/Slack tokens, hard-coded credentials, passwords in URLs, world-readable fleet tokens, `.offgrid`/`.env` missing from `.gitignore`, public council members and remote endpoints. Findings are severity-ranked with the file, line and a fix; the secret itself is masked. Changed files are reviewed automatically at the end of every agent run and appended to `.offgrid/security.jsonl`; `--no-security-review` turns that off. The command exits `2` when a critical finding exists, so it can gate a script.

Runtime immunity is the other half: Studio, phone, fleet, sync and first-run setup all feed a per-workspace sentinel. It records vulnerability probes, authentication failures, cross-origin attempts and request-rate spikes in `.offgrid/immune/` (private files, `0600` where supported), builds salted repeat-offender profiles, prints high-severity alerts, and contains hostile non-loopback sources with an application-layer `429` and an escalating, expiring block. Loopback is never auto-blocked, so an attack cannot lock the owner out. `offgrid security sentinel` shows active blocks, recent alerts and tracked sources; `--export PATH` writes a private JSON evidence report, and `--block`/`--unblock IP` let the owner contain or release a source. This is local defence, not retaliation: it never scans back, attacks an actor, or sends evidence anywhere.

`security map` reads the OS connection table (`ss`, then `netstat`) and renders listeners and live connections as a tree, flagging wildcard listeners and traffic to public addresses. It does not scan other hosts, resolve names or open sockets, and it says so: process names usually need root, other devices are invisible, and without `ss`/`netstat` there is no map.

`security watch` saves a private (mode 0600) baseline of this machine's listeners and outbound public endpoints in `.offgrid/watch.json`, then reports new, removed and changed sockets on later runs. `--save` accepts the current view as the new baseline; a new wildcard listener exits `2` so a timer or script can notice. This is a **local change detector, not surveillance detection**: it cannot know about a warrant, a phone tap, another device, or collection happening outside this computer. No software on the machine can honestly promise that. If you suspect surveillance, check your router and OS logs, use full-disk encryption and a firewall, and talk to a lawyer; do not trust a tool that claims it can detect a warrant.

`security watch --review --interval 300` is the workspace-review mode (`--review`, `--reviews`, `--interval` or `--once` selects it). It re-reviews the full workspace every five minutes by default, compares the result with the most recent review logged in `.offgrid/security.jsonl`, and prints only findings that were not in that review. Each pass is logged, so the next pass compares against it. With no earlier review, every current finding counts as new. `--once` runs one pass and returns `2` only when a newly reported finding is critical; `--json` emits the new findings under `findings`, with `reviewed` showing the size of the full current result. A changed line is treated as a new location. Run it in the foreground while you work, or use the background service below; it is still a finite checklist rather than a firewall or antivirus.

On Linux with systemd, `offgrid security watch --review --install-timer` writes a user service and timer under `~/.config/systemd/user` (or `$XDG_CONFIG_HOME/systemd/user`), reloads the user manager, and enables the timer immediately. It uses the same one-shot workspace review every five minutes by default and needs no terminal to stay open. Check it with `systemctl --user list-timers`, follow it with `journalctl --user -u <service>` (the install output prints the exact name), and remove it with `offgrid security watch --remove-timer`. The timer is per workspace, keeps its history in that workspace's `.offgrid/security.jsonl`, and still runs as your user; it does not install a system service or require root. This is not available on systems without systemd.

For a long-running review loop instead of a periodic timer, `offgrid security watch --review --install-service` generates and starts a separate continuous user service (`Type=simple`, `Restart=on-failure`) that runs the review every `--interval` seconds. Use `--service-file PATH` to generate the unit without enabling it, or `--write-service` as an alias; this works without systemctl and is useful for reviewing or packaging the unit. `offgrid security watch --remove-service` stops and removes the continuous unit. The service and timer use different names, so installing one does not overwrite the other; choose the mode that fits your machine rather than enabling both.

It will not encrypt the running system. Full-disk encryption is a pre-boot, platform operation (BitLocker, FileVault, LUKS); doing it live can leave the machine unbootable with no way back. `security plan` gives the supported route and the backup warning. For data, `encrypt` uses OpenSSL AES-256-CBC with a fresh salt and PBKDF2, adds an HMAC-SHA256 tag so a wrong passphrase or a modified file is caught before any plaintext is written, refuses system paths, the home directory, the workspace and anything inside it, and takes the passphrase from `--passphrase-env` or a TTY prompt, never from argv. It also says plainly that encrypting a file does not erase the plaintext.

Limits: the review is a checklist, not a firewall or an antivirus; it cannot see a secret computed at runtime, and phrase-based checks can miss unusual wording. Runtime immunity sees requests after TCP reaches OffGrid, so it cannot stop packet floods, on-path traffic or attacks on other services; blocks can affect a shared NAT address, and logs are capped. The connection map is a snapshot of this machine, not a history and not other devices. There is no key management beyond the passphrase: lose it and the data is gone.

## Safety

This runs on your real machine, so the defaults are conservative:

- **Workspace confinement** — path resolution rejects anything outside the workspace root, symlinks included.
- **Command policy** — `ask` (default) prompts before every shell command; `auto` allows them but *still* requires approval for the destructive list; `deny` blocks the shell entirely.
- **Never allowed**, even with `--auto`: `rm -rf /`, `rm -rf ~`, `mkfs`, `dd` to a block device, fork bombs, shutdown/reboot, drive formatting.
- **Approval required**: `sudo`, `git push`, `git reset --hard`, `git clean -fd`, recursive `rm`, `chmod -R 777`, `killall`.
- **Offline mode** — `--offline` refuses `curl`/`wget`/`ssh`, package installs and remote git, so an offline machine never fails on a download it cannot do.
- **Loopback only** — a provider pointing anywhere other than localhost is refused unless you pass `--allow-remote`.
- **No hidden egress** — no telemetry, no update checks, no analytics. Network features are opt-in: the model endpoint, `--fleet`, `--council-public`, explicit `offgrid sync` peers, and scheduled sync passes. Sync sends accepted notes only, and incoming notes stay pending.

## Configuration

Defaults are fine. Override per project with `.offgrid.json` in the workspace, globally with `$OFFGRID_CONFIG`, or per run with flags.

```json
{
  "endpoint": "http://127.0.0.1:8080/v1",
  "endpoints": [],
  "model": "qwen2.5-coder-7b",
  "command_policy": "ask",
  "network": "deny",
  "parallel": 2,
  "max_turns": 12,
  "effort": "best",
  "scale": true,
  "fleet": false,
  "fleet_port": 8776,
  "sync_peers": [],
  "sync_port": 8778,
  "sync_interval": 900,
  "sync_allow_http": false,
  "security_review": true,
  "principal": "the local user",
  "household": [],
  "caretaker": "",
  "caretaker_household": [],
  "review_rounds": -1,
  "test_fix_rounds": -1,
  "verify_command": "python3 -m pytest -q",
  "verbose": 2,
  "speak": false,
  "voice": "",
  "self_improve_idle": false,
  "self_improve_idle_minutes": 15,
  "self_improve_retention_days": 30,
  "self_improve_keep": 20,
  "maintenance_interval": 3600,
  "maintenance_improve": false
}
```

Environment: `OFFGRID_ENDPOINT`, `OFFGRID_MODEL`, `OFFGRID_API_KEY`, `OFFGRID_TEMPERATURE`, `OFFGRID_MAX_TOKENS`, `OFFGRID_MAX_TURNS`, `OFFGRID_PARALLEL`, `OFFGRID_COMMAND_POLICY`, `OFFGRID_VERIFY`, `OFFGRID_TIMEOUT`, `OFFGRID_OFFLINE=1`, `OFFGRID_NO_MEMORY=1`, `OFFGRID_COUNCIL=1`, `OFFGRID_COUNCIL_PUBLIC=1`, `OFFGRID_COUNCIL_MEMBERS`, `OFFGRID_LIBRARY`, `OFFGRID_RESEARCH_ONLINE=1`, `OFFGRID_RESEARCH_TIMEOUT`, `OFFGRID_RESEARCH_CACHE`, `OFFGRID_RESEARCH_CACHE_TTL`, `OFFGRID_RESEARCH_REFRESH=1`, `OFFGRID_STUDIO_KEY`, `OFFGRID_STUDIO_KEY_FILE`, `OFFGRID_ENDPOINTS`, `OFFGRID_FLEET=1`, `OFFGRID_FLEET_PORT`, `OFFGRID_FLEET_TOKEN`, `OFFGRID_SYNC_PEERS`, `OFFGRID_SYNC_PORT`, `OFFGRID_SYNC_ALLOW_HTTP=1`, `OFFGRID_SYNC_TOKEN`, `OFFGRID_PRINCIPAL`, `OFFGRID_HOUSEHOLD`, `OFFGRID_CARETAKER`, `OFFGRID_CARETAKER_HOUSEHOLD`, `OFFGRID_NO_SCALE=1`, `OFFGRID_CONTEXT`, `OFFGRID_COUNCIL_AUTO=0`, `OFFGRID_SPEAK=1`, `OFFGRID_VOICE`, `OFFGRID_IMPROVE_WHEN_IDLE=1`, `OFFGRID_IMPROVE_IDLE_MINUTES`, `OFFGRID_IMPROVE_RETENTION_DAYS`, `OFFGRID_IMPROVE_KEEP`, `OFFGRID_MAINTENANCE_INTERVAL`, `OFFGRID_MAINTENANCE_IMPROVE=1`, `NO_COLOR=1`.

`-1` on `review_rounds`, `test_fix_rounds`, `review_passes`, `plan_candidates` and `quality_rounds` means "use the effort profile"; any explicit number wins over it. Verification auto-detects `pytest`, `cargo test`, `go test ./...` and `npm test`.

## How it works

Small, boring, and readable on purpose:

1. **Briefing** — the workspace tree, manifests and recent commits go into the planner's prompt.
2. **Plan** — the planner returns JSON: steps, roles, files, dependencies, verify command. Under `best` it drafts several plans and a `critic` chooses or merges. Parsed leniently; a garbage plan degrades to one coder step rather than crashing.
3. **Agent loop** — each agent gets its own system prompt, tool allowlist and turn budget. It calls tools, sees results, and stops when it calls `finish`, replies without a tool call, or runs out of turns.
4. **Execution** — steps run in dependency waves, optionally concurrently.
5. **Quality gate** — deterministic checks on changed files (placeholders, stubs, syntax, JSON). Defects go back to a coder before review.
6. **Review** — the real unified diff goes to the reviewer; `changes` sends it back to a coder with the issues, bounded by `review_rounds`. Under `best` there are two passes and the second is adversarial.
7. **Verify** — the verify command runs in a sandboxed shell; failures go back to a coder with the actual output, bounded by `test_fix_rounds`. If it still fails, one escalated attempt runs before the run admits the failure.
8. **Report** — the lead summarises honestly, including "not verified" when nothing proved it.
9. **Log** — the whole run is appended to `.offgrid/<timestamp>.jsonl`.

Every stage is tolerant: a planner that returns prose, a reviewer that returns garbage, a model that refuses Python function calling, or a server that dies mid-run all degrade instead of exploding.

## Development

```console
python3 -m unittest discover -s tests -t .   # full suite, no network, no model
python3 scripts/run_tests_parallel.py --jobs 4  # same suite in balanced shards
node --test ci-badge/worker.test.js          # badge worker freshness and publish tests
python3 scripts/demo.py                      # full team run against a scripted model
```

The badge worker tests need Node 24 or newer: the write-path tests run against
an in-memory database through Node's built-in `node:sqlite`.

The suite runs the entire pipeline — planner, coder, tester, reviewer, lead, archivist, verification and the fix loop — against the packaged scripted server (`offgrid/fake_llm.py`), including the no-native-tools fallback path, plus memory ranking, council privacy gates, library indexing and the honesty contract. No downloads, no keys, no GPU.

More documentation: [CONTRIBUTING.md](CONTRIBUTING.md) for development and packaging checks, [SECURITY.md](SECURITY.md) for the threat model and reporting route, [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) for common failures, [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md) for a release audit, [docs/RUNTIME_UPDATE.md](docs/RUNTIME_UPDATE.md) for runtime update and rollback, and [docs/ROADMAP.md](docs/ROADMAP.md) for the install-integrity and runtime-update roadmap.

### Adding a tool

Add a method plus a JSON schema in `offgrid/tools.py` and list it in `ALL_TOOLS`. The model sees the schema; the safety checks apply automatically when it uses `run_command`.

### Adding an agent

Add an `AgentSpec` to `ROSTER` in `offgrid/agents.py` with a role prompt in `offgrid/prompt.py`, and let the planner assign steps to it. Unknown role names from a planner are aliased, never fatal.

## CI

The [Tests workflow](https://github.com/experiencingtheview/offgrid/actions/workflows/tests.yml)
runs on every push, pull request, manual dispatch, and once a week on a
schedule. It checks:

- the full suite on Python 3.9, 3.10 and 3.12 (Ubuntu 22.04 and Windows) in
  balanced parallel shards;
- the private-data guard over tracked files and public ZIP archives;
- the badge worker's tests — the staleness rule and the status publish endpoint — run on Node 24 with `node --test ci-badge/worker.test.js`;
- a clean wheel install and the portable bundle it builds and runs;
- installed-wheel smoke tests on Windows and macOS.

Run the same suite locally with:

```console
python3 scripts/run_tests_parallel.py --jobs 4
```

It needs no network, model server, API key or GPU. The badge is served by a
public read-only status endpoint, and the workflow publishes the latest result
for `main` there, so viewing it does not require a GitHub sign-in. Once that
result is more than a week old the badge reports `stale` instead of the last
result, so a badge that stopped updating does not keep looking green.

## Limits, honestly

- Local models make mistakes. The review and test loop catches many, not all. Read the diff.
- No internet lookup: no docs, no Stack Overflow, no package installs. It works from your repo and the model's weights.
- Context windows are small on consumer hardware; big files are read in windows and long histories are trimmed.
- `--parallel 2+` is only safe for genuinely independent steps. Two agents editing the same file will clobber each other; keep it at 1 when steps are coupled.
- CPU-only inference is slow. A 7B run of a few steps takes minutes.
- Prebuilt llama.cpp builds are per-platform; a USB stick built on x86-64 Linux will not run on an Apple Silicon laptop. Run the builder once per platform, or install Ollama on the target.
- The security review is a finite checklist, not a proof. It cannot see a secret computed at runtime, and it does not watch the network.
- Full-disk encryption remains an OS operation. OffGrid encrypts chosen files and folders only, and cannot erase their plaintext.
- `--speak` is output only. It uses the OS voice. For microphone input, `--voice-chat` needs a local speech-to-text model; Windows SAPI is built in, while Linux and macOS need a local Whisper/whisper.cpp install, and no speech model is bundled.
- Self-improvement is gated but still model-generated. Review the diff; snapshots cover only the files in the request and are not a substitute for git or a full backup.
- The server maintenance loop is not a process supervisor and does not expose an HTTP service. Run it under systemd or your existing supervisor; it only prunes old terminal request snapshots and never applies code.

## License

MIT. Yours to fork, ship and sell. The models you download have their own licences (Qwen2.5-Coder, Qwen3.6-35B-A3B, Qwen3-Next-80B-A3B and Mellum2.1 are Apache-2.0).
